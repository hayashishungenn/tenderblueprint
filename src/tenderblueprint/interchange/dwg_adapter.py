"""DWG -> DXF 转换适配层（Phase 12，仅转换，不写回 DWG）。

能力边界（不得据此宣称原生兼容 DWG，见 ADR-0050 与 docs/commercial-formats.md）：

- 只做转换：``convert_dwg_to_dxf`` 以子进程调用用户自备的转换工具，
  把 DWG 转为 DXF，并以 ezdxf 审计输出 DXF 后返回 IR 摘要
  （图层/单位/extents/实体计数），强制 ``measurement_allowed=false``
  （无标定依据时只能做几何索引，不能计量，与 ADR-0030 一致）；
- 写回恒不可用：``write_dwg`` 恒抛 ``not_implemented``（备选 ACadSharp
  （MIT，.NET，仅 ≤R2018 读写可靠）/ ODA File Converter（商业授权、
  禁再分发）均需单独授权与真实验证，本项目不捆绑任何二进制）；
- 工具缺失/授权未确认显式失败（``tool_missing`` / ``blocked_no_license``），
  不自动下载、不捆绑 GPL 或商业二进制；AutoCAD 打开验证固定为
  ``null`` / ``pending``，不伪造“已用 AutoCAD 验证”。

工具路线（全部为外部子进程，GPL/商业二进制与本项目代码隔离）：

1. LibreDWG ``dwg2dxf``（GPL-3.0+，用户自备）：按
   ``dwg2dxf -o <out.dxf> <in.dwg>`` 约定调用，``execution`` 隔离进程边界。
2. ODAFileConverter（商业授权、禁再分发，用户自备）：按
   ``ODAFileConverter <in_dir> <out_dir> "ACAD2018" "DXF"`` 约定调用；
   未显式确认商业授权（``commercial_license_confirmed=True``）时
   恒在启动前以 ``blocked_no_license`` 阻塞。

失败码（``DwgAdapterError.code``，稳定，便于测试断言）：

- ``tool_missing``：未找到/指定的转换工具不存在，或缺少 ezdxf 校验后端；
- ``blocked_no_license``：ODA 商业授权未被显式确认，转换被阻塞；
- ``conversion_failed``：子进程非零退出、输出 DXF 未生成、输入不可读；
- ``dxf_invalid``：输出 DXF 无法解析或 ezdxf 审计报告错误；
- ``timeout``：子进程超过 ``timeout_s``。
"""

from __future__ import annotations

import hashlib
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

__all__ = [
    "DwgAdapterError",
    "convert_dwg_to_dxf",
    "write_dwg",
    "probe_tools",
    "DEFAULT_TIMEOUT_S",
]

DEFAULT_TIMEOUT_S = 120.0

_LIBREDWG = "libredwg"
_ODA = "oda"

# 目标软件验证固定为未验（本切片无 AutoCAD 授权环境，不伪造验证结论）。
_TARGET_SOFTWARE_VALIDATION = {
    "auto_cad_open_verified": None,
    "status": "pending",
}

_SCALE_UNVERIFIED = {
    "status": "unverified",
    "units_source": "header",
    "measurement_allowed": False,
}

# DXF $INSUNITS 代码到单位名称（与 ingest/drawings.py 口径一致；0/未知记 unknown）。
_INSUNITS_NAMES = {
    1: "in", 2: "ft", 3: "mi", 4: "mm", 5: "cm", 6: "m", 7: "km",
    8: "microinch", 9: "mil", 10: "yd", 11: "angstrom", 12: "nm",
    13: "micron", 14: "dm", 15: "dam", 16: "hm", 17: "Gm", 18: "au",
    19: "ly", 20: "pc", 21: "us_survey_ft", 22: "us_survey_in",
    23: "us_survey_yd", 24: "us_survey_mi",
}

_EXTENTS_SENTINEL = 1e19


class DwgAdapterError(RuntimeError):
    """DWG 转换失败。code 稳定，便于测试断言（见模块 docstring）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


# ---------------------------------------------------------------------------
# 工具探测与调用契约
# ---------------------------------------------------------------------------


def probe_tools() -> dict:
    """在 PATH 中探测 dwg2dxf（LibreDWG）与 ODAFileConverter 的存在性。"""
    return {
        "dwg2dxf": shutil.which("dwg2dxf"),
        "odafileconverter": shutil.which("ODAFileConverter"),
    }


def _normalize_tool(tool: str) -> str:
    key = str(tool or "auto").strip().lower()
    if key in ("auto", ""):
        return "auto"
    if key in (_LIBREDWG, "dwg2dxf", "libredwg-dwg2dxf"):
        return _LIBREDWG
    if key in (_ODA, "odafileconverter", "oda-file-converter"):
        return _ODA
    raise ValueError(
        f"未知 tool={tool!r}（只支持 'auto'、'libredwg' 与 'oda'）"
    )


def _infer_tool_kind(candidate: Path) -> str | None:
    """按可执行文件名推断工具种类（R1.8）：含 oda 字样的判为 ODA。"""
    stem = candidate.name.lower()
    for suffix in (".exe", ".py", ".bat", ".cmd", ".com"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    if "oda" in stem:
        return _ODA
    if "dwg2dxf" in stem or "libredwg" in stem:
        return _LIBREDWG
    return None


def _blocked_oda_message() -> DwgAdapterError:
    return DwgAdapterError(
        "blocked_no_license",
        "ODAFileConverter 为商业授权工具且禁再分发：未显式确认商业授权"
        "（commercial_license_confirmed=True）前不启动转换。"
        "请改用用户自备的 LibreDWG dwg2dxf，或在确认授权后重试。",
        {
            "reason": "oda_license_unconfirmed",
            "required_license": "ODA File Converter commercial license",
        },
    )


def _resolve_tool(
    tool: str,
    tool_path: str | Path | None,
    commercial_license_confirmed: bool,
) -> tuple[str, str, str]:
    """返回 (工具种类, 可执行路径, 显示名)。失败显式抛错，不自动下载。"""
    requested = _normalize_tool(tool)

    if tool_path is not None:
        candidate = Path(tool_path).expanduser()
        # R1.8：tool="auto" 配 ODAFileConverter 路径不得误判为
        # LibreDWG 绕过商业授权门禁。按文件名识别（oda* 或
        # odafileconverter* 含 .exe/.py），命中 ODA 必须先核授权。
        inferred = _infer_tool_kind(candidate)
        effective = requested
        if requested == "auto":
            effective = inferred or _LIBREDWG
        if effective == _ODA and not commercial_license_confirmed:
            raise _blocked_oda_message()
        if effective == _ODA and requested != _ODA and inferred is None:
            raise DwgAdapterError(
                "tool_missing",
                "tool='auto' 配 tool_path 时无法按文件名识别 ODAFileConverter，"
                "请显式指定 tool='oda' 与 commercial_license_confirmed=True。",
                {"tool_path": str(candidate), "reason": "oda_kind_ambiguous"},
            )
        if not candidate.is_file():
            raise DwgAdapterError(
                "tool_missing",
                f"指定的转换工具不存在: {candidate}"
                "（本项目不捆绑、不自动下载 GPL/商业二进制，请自备并以 tool_path 指定）",
                {"tool_path": str(candidate)},
            )
        kind = effective
        display = "ODAFileConverter" if kind == _ODA else "dwg2dxf (LibreDWG)"
        return kind, str(candidate), display

    if requested == _LIBREDWG:
        found = shutil.which("dwg2dxf")
        if not found:
            raise DwgAdapterError(
                "tool_missing",
                "未在 PATH 中找到 dwg2dxf（LibreDWG，用户自备，GPL-3.0+）。"
                "本项目不捆绑、不自动下载；请安装后以 tool_path 指定或加入 PATH。",
                {"tool": "dwg2dxf"},
            )
        return _LIBREDWG, found, "dwg2dxf (LibreDWG)"

    if requested == _ODA:
        if not commercial_license_confirmed:
            raise _blocked_oda_message()
        found = shutil.which("ODAFileConverter")
        if not found:
            raise DwgAdapterError(
                "tool_missing",
                "未在 PATH 中找到 ODAFileConverter（商业授权，用户自备）。"
                "本项目不捆绑、不自动下载、不得再分发；请自备后以 tool_path 指定。",
                {"tool": "ODAFileConverter"},
            )
        return _ODA, found, "ODAFileConverter"

    # auto：优先 LibreDWG（无商业授权门槛）；仅有 ODA 时先核授权。
    found_libredwg = shutil.which("dwg2dxf")
    if found_libredwg:
        return _LIBREDWG, found_libredwg, "dwg2dxf (LibreDWG)"
    found_oda = shutil.which("ODAFileConverter")
    if found_oda:
        if not commercial_license_confirmed:
            error = _blocked_oda_message()
            error.details = {
                **error.details,
                "reason": "oda_found_license_unconfirmed",
                "found_path": found_oda,
            }
            raise error
        return _ODA, found_oda, "ODAFileConverter"
    raise DwgAdapterError(
        "tool_missing",
        "未在 PATH 中找到 dwg2dxf（LibreDWG）或 ODAFileConverter（商业）。"
        "本项目不捆绑、不自动下载 GPL/商业二进制；请自备工具后以 tool_path 指定，"
        "或改用 DXF/PDF 输入（DXF 几何索引见 ingest/drawings.py）。",
        {"reason": "no_conversion_tool_found"},
    )


def _exe_prefix(executable: str) -> list[str]:
    """可执行前缀：.py 经当前解释器运行（便于测试假工具），其余直调。"""
    if Path(executable).suffix.lower() == ".py":
        return [sys.executable, executable]
    return [executable]


def _probe_tool_version(kind: str, executable: str, timeout_s: float) -> str | None:
    """尽力探测工具版本（仅 LibreDWG 支持 --version 约定）；失败返回 None。"""
    if kind != _LIBREDWG:
        return None
    try:
        completed = subprocess.run(
            [*_exe_prefix(executable), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=min(10.0, timeout_s),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    output = (completed.stdout or "").strip()
    if not output:
        return None
    return output.splitlines()[0][:200]


# ---------------------------------------------------------------------------
# DXF 校验与 IR 摘要
# ---------------------------------------------------------------------------


def _finite_float(value: object, default: float | None = None) -> float | None:
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def _header_point(doc: object, var_name: str) -> dict | None:
    try:
        raw = doc.header.get(var_name)  # type: ignore[attr-defined]
    except Exception:
        return None
    if raw is None:
        return None
    try:
        point = {"x": float(raw.x), "y": float(raw.y), "z": float(raw.z)}
    except Exception:
        try:
            seq = list(raw)
            point = {
                "x": float(seq[0]),
                "y": float(seq[1]) if len(seq) > 1 else 0.0,
                "z": float(seq[2]) if len(seq) > 2 else 0.0,
            }
        except Exception:
            return None
    if any(not math.isfinite(v) for v in point.values()):
        return None
    if any(abs(v) >= _EXTENTS_SENTINEL for v in point.values()):
        return None
    return point


def _summarize_dxf(dxf_path: Path) -> dict:
    """以 ezdxf 读取并审计输出 DXF，返回 IR 摘要（校验失败显式抛错）。"""
    try:
        import ezdxf
    except ImportError as exc:
        raise DwgAdapterError(
            "tool_missing",
            "缺少可选后端 ezdxf，无法校验/摘要输出 DXF。"
            "请安装：uv sync --extra ingest（或 --extra dev/--all-extras）",
            {"reason": f"ezdxf_missing: {exc}", "install_hint": "uv sync --extra ingest"},
        ) from exc

    try:
        doc = ezdxf.readfile(str(dxf_path))
    except Exception as exc:
        raise DwgAdapterError(
            "dxf_invalid",
            f"输出 DXF 无法由 ezdxf 解析: {exc}",
            {"dxf_path": str(dxf_path), "error": str(exc)},
        ) from exc

    try:
        auditor = doc.audit()
        has_errors = bool(getattr(auditor, "has_errors", False))
        error_count = len(getattr(auditor, "errors", None) or [])
    except Exception as exc:
        raise DwgAdapterError(
            "dxf_invalid",
            f"输出 DXF 最终审计失败: {exc}",
            {"dxf_path": str(dxf_path), "error": str(exc)},
        ) from exc
    if has_errors:
        raise DwgAdapterError(
            "dxf_invalid",
            f"输出 DXF 未通过 ezdxf 审计（errors={error_count}）",
            {"dxf_path": str(dxf_path), "error_count": error_count},
        )

    try:
        units_code_raw = doc.header.get("$INSUNITS")
    except Exception:
        units_code_raw = None
    units_code_float = _finite_float(units_code_raw)
    units_code = int(units_code_float) if units_code_float is not None else None
    units_name = "unknown"
    if units_code is not None and units_code != 0:
        units_name = _INSUNITS_NAMES.get(units_code, "unknown")

    extmin = _header_point(doc, "$EXTMIN")
    extmax = _header_point(doc, "$EXTMAX")
    extents = (
        {"min": extmin, "max": extmax, "extmin": extmin, "extmax": extmax}
        if extmin is not None or extmax is not None
        else None
    )

    layer_names: list[str] = []
    try:
        for layer in doc.layers:
            layer_names.append(str(layer.dxf.name))
    except Exception:
        layer_names = []

    entity_type_counts: dict[str, int] = {}
    entity_count = 0
    try:
        layouts = list(doc.layouts)
    except Exception:
        layouts = []
    for layout in layouts:
        try:
            entities = list(layout)
        except Exception:
            entities = []
        for entity in entities:
            try:
                entity_type = str(entity.dxftype())
            except Exception:
                entity_type = type(entity).__name__
            entity_type_counts[entity_type] = entity_type_counts.get(entity_type, 0) + 1
            entity_count += 1

    return {
        "dxfversion": str(doc.dxfversion) if getattr(doc, "dxfversion", None) else None,
        "units": {"code": units_code, "name": units_name},
        "extents": extents,
        "layers": layer_names,
        "entity_count": entity_count,
        "entity_type_counts": dict(sorted(entity_type_counts.items())),
        "scale": dict(_SCALE_UNVERIFIED),
        "measurement_allowed": False,
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# 公开入口
# ---------------------------------------------------------------------------


def convert_dwg_to_dxf(
    path: str | Path,
    out_dir: str | Path,
    *,
    tool: str = "auto",
    tool_path: str | Path | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    commercial_license_confirmed: bool = False,
) -> dict:
    """把 DWG 转为 DXF（子进程），审计输出后返回 IR 摘要。

    - ``tool="auto"``（默认）：优先 PATH 中的 LibreDWG ``dwg2dxf``；
      仅发现 ODAFileConverter 时须先置 ``commercial_license_confirmed=True``。
    - ``tool="libredwg"`` / ``tool="oda"``：显式指定路线；
      ``tool_path`` 给出时优先于 PATH（须为已存在文件）。
    - 输出 DXF 固定写入 ``out_dir/<输入主名>.dxf``；返回摘要强制
      ``measurement_allowed=false``，含 ``dxf_path``、源/输出哈希、
      工具名与版本（尽力探测）、图层/单位/extents/实体计数与 provenance。
    """
    if timeout_s is None or float(timeout_s) <= 0:
        raise ValueError(f"timeout_s 必须为正数: {timeout_s!r}")
    timeout_value = float(timeout_s)

    input_path = Path(path).expanduser()
    if not input_path.is_file():
        raise DwgAdapterError(
            "conversion_failed",
            f"DWG 输入文件不存在或不是普通文件: {input_path}",
            {"reason": "input_missing", "input": str(input_path)},
        )
    output_dir = Path(out_dir).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    dxf_out = output_dir / (input_path.stem + ".dxf")

    kind, executable, display_name = _resolve_tool(
        tool, tool_path, commercial_license_confirmed
    )
    version = _probe_tool_version(kind, executable, timeout_value)

    # R1.8：ODA 按目录转换，须隔离输入（仅目标单个 DWG）避免同目录
    # 全部 DWG 被转换；隔离输出目录转换后原子移至目标路径，清理陈旧
    # 输出，临时目录在 finally 中清理。
    oda_tmp = None
    if kind == _ODA:
        oda_tmp = tempfile.TemporaryDirectory(prefix="tb-oda-")
        iso_in = Path(oda_tmp.name) / "in"
        iso_out = Path(oda_tmp.name) / "out"
        iso_in.mkdir(parents=True, exist_ok=True)
        iso_out.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(input_path.resolve()), str(iso_in / input_path.name))
        command = [
            *_exe_prefix(executable),
            str(iso_in.resolve()),
            str(iso_out.resolve()),
            "ACAD2018",
            "DXF",
        ]
    else:
        iso_out = None
        command = [
            *_exe_prefix(executable),
            "-o",
            str(dxf_out),
            str(input_path.resolve()),
        ]

    started = time.monotonic()
    try:
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_value,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise DwgAdapterError(
                "timeout",
                f"DWG 转换超时（>{timeout_value} 秒）: {display_name}",
                {"timeout_s": timeout_value, "tool": display_name},
            ) from exc
        except OSError as exc:
            raise DwgAdapterError(
                "tool_missing",
                f"无法启动转换工具 {display_name}: {exc}",
                {"tool": display_name, "executable": executable, "error": str(exc)},
            ) from exc
        elapsed = time.monotonic() - started

        if completed.returncode != 0:
            raise DwgAdapterError(
                "conversion_failed",
                f"DWG 转换失败（{display_name} 退出码 {completed.returncode}）",
                {
                    "tool": display_name,
                    "exit_code": completed.returncode,
                    "stderr_tail": (completed.stderr or "")[-500:],
                    "stdout_tail": (completed.stdout or "")[-500:],
                },
            )
        if kind == _ODA:
            produced = iso_out / (input_path.stem + ".dxf")
            if not produced.is_file():
                raise DwgAdapterError(
                    "conversion_failed",
                    f"转换工具退出成功但未生成输出 DXF: {dxf_out}",
                    {"tool": display_name, "reason": "output_missing", "dxf_path": str(dxf_out)},
                )
            output_dir.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(prefix=f".{input_path.stem}.", suffix=".tmp", dir=str(output_dir.resolve()))
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(produced.read_bytes())
                os.replace(tmp_name, dxf_out)
            except BaseException:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        elif not dxf_out.is_file():
            raise DwgAdapterError(
                "conversion_failed",
                f"转换工具退出成功但未生成输出 DXF: {dxf_out}",
                {"tool": display_name, "reason": "output_missing", "dxf_path": str(dxf_out)},
            )
    finally:
        if oda_tmp is not None:
            oda_tmp.cleanup()

    summary = _summarize_dxf(dxf_out)
    result: dict = {
        "source_format": "dwg",
        "converted_format": "dxf",
        "dxf_path": str(dxf_out),
        "source_sha256": _sha256_file(input_path),
        "dxf_sha256": _sha256_file(dxf_out),
        "tool": {
            "name": display_name,
            "kind": kind,
            "version": version,
            "path": executable,
            "license_note": (
                "LibreDWG GPL-3.0+，用户自备子进程隔离，本项目不捆绑"
                if kind == _LIBREDWG
                else "ODA 商业授权（用户已确认），禁再分发，本项目不捆绑"
            ),
        },
        "target_software_validation": dict(_TARGET_SOFTWARE_VALIDATION),
        "provenance": {
            "tool": display_name,
            "tool_version": version,
            "exit_code": completed.returncode,
            "elapsed_s": round(elapsed, 3),
            "timeout_s": timeout_value,
        },
    }
    result.update(summary)
    return result


def write_dwg(*args: object, **kwargs: object) -> None:
    """写回 DWG：恒不可用（无验证路线）。

    备选路线与授权前提：ACadSharp（MIT，.NET，≤R2018 读写；
    高版本写回不可靠）、ODA File Converter（商业授权、禁再分发）。
    两者均需单独选型、授权核实与真实样本验证后另行决策，不在本切片内。
    """
    _ = (args, kwargs)
    raise DwgAdapterError(
        "not_implemented",
        "不支持写回 DWG：无验证写回路线。"
        "备选 ACadSharp（MIT，.NET，仅 ≤R2018 读写可靠）与 "
        "ODA File Converter（商业授权且禁再分发）均需核实授权、"
        "并以真实 DWG 样本完成读写往返验证后另行决策；本切片仅提供 "
        "DWG->DXF 转换适配（convert_dwg_to_dxf）。",
        {
            "reason": "no_verified_write_route",
            "alternatives": [
                "ACadSharp (MIT, .NET, <=R2018 reliable)",
                "ODA File Converter (commercial license, no redistribution)",
            ],
        },
    )
