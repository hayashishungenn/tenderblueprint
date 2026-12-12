"""商业宿主探针与开放格式导出（Phase 15，ADR-0052）。

边界（不得粉饰）：

- Revit / SketchUp / 3ds Max / Navisworks 都是宿主内 API：没有独立的
  RVT/SKP/MAX/NWD 解析库 Python 层可直接调用。本模块只做本机只读探测
  （安装路径/注册表/版本线索），不启动宿主、不联网、不假装授权。
- 探针状态只有端的证据才写 ``available``；本环境下从不验证许可证状态，
  因此探测到安装也只能写 ``installed_unverified``；许可证未核实项如实标注。
- ``export_open_format`` 只写 PLY/XYZ 开放格式并标注 TenderBlueprint 生成；
  请求 RVT/SKP/MAX/NWD 一律显式拒绝、不落盘；IFC/GLB 的点云导出在本适配器
  未实现（需 Phase 13 模型管线/`trimesh` 另行引入并验证），同样显式拒绝，
  不以空文件或改扩展名冒充。
- Navisworks 只维护插件事务契约（版本匹配、要素集交），不在 Python 层
  伪造 .NET 插件；插件本体须按 Navisworks 大版本在 .NET 环境自编译。
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

__all__ = [
    "CommercialAdapterError",
    "HOSTS",
    "PROBE_STATUSES",
    "NATIVE_COMMERCIAL_EXTENSIONS",
    "probe_host",
    "probe_all_hosts",
    "navisworks_plugin_contract",
    "export_open_format",
]

PROBE_STATUSES = (
    "not_installed",
    "installed_unverified",
    "version_mismatch",
    "license_unverified",
    "available",
    "not_implemented",
)

# 商业原生格式扩展名：本模块明确不支持写入（申请即拒绝、不落盘）
NATIVE_COMMERCIAL_EXTENSIONS = (".rvt", ".skp", ".max", ".nwd", ".dwg")

HOSTS: dict[str, dict[str, Any]] = {
    "revit": {
        "display_name": "Autodesk Revit",
        "aliases": ("revit", "autodesk revit"),
        "executables": ("Revit.exe",),
        "install_globs": ("Autodesk/Revit*", "Autodesk/*Revit*"),
        "registry_roots": (r"SOFTWARE\Autodesk\Revit",),
    },
    "sketchup": {
        "display_name": "SketchUp",
        "aliases": ("sketchup", "trimble sketchup"),
        "executables": ("SketchUp.exe",),
        "install_globs": ("SketchUp*", "Trimble/SketchUp*", "SketchUp/SketchUp*"),
        "registry_roots": (r"SOFTWARE\SketchUp", r"SOFTWARE\Trimble\SketchUp"),
    },
    "3ds_max": {
        "display_name": "Autodesk 3ds Max",
        "aliases": ("3ds_max", "3ds max", "3dsmax", "max", "autodesk 3ds max"),
        "executables": ("3dsmax.exe", "3dsMax.exe"),
        "install_globs": ("Autodesk/3ds Max*", "Autodesk/*3ds*"),
        "registry_roots": (r"SOFTWARE\Autodesk\3dsMax",),
    },
    "navisworks": {
        "display_name": "Autodesk Navisworks",
        "aliases": ("navisworks", "autodesk navisworks", "nwd", "nwf"),
        "executables": (
            "Navisworks Freedom.exe",
            "Navisworks Manage.exe",
            "Navisworks Simulate.exe",
            "Roamer.exe",
            "nwmain.exe",
        ),
        "install_globs": ("Autodesk/Navisworks*", "Autodesk/*Navisworks*"),
        "registry_roots": (r"SOFTWARE\Autodesk\Navisworks",),
    },
}

_VERSION_RE = re.compile(r"(20\d{2}|\d+\.\d+(?:\.\d+)?)")


class CommercialAdapterError(ValueError):
    """商业适配输入无效/原生格式申请/后端缺失。code 稳定，便于测试断言。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _canonical_host(host: str) -> str | None:
    if not isinstance(host, str) or not host.strip():
        return None
    key = host.strip().lower()
    if key in HOSTS:
        return key
    for canonical, spec in HOSTS.items():
        if key in spec["aliases"]:
            return canonical
    return None


def _default_install_roots() -> list[Path]:
    roots: list[Path] = []
    for env_name in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(env_name)
        if base:
            roots.append(Path(base))
    roots.append(Path("C:/Program Files"))
    roots.append(Path("C:/Program Files (x86)"))
    # 去重且只保留目录型候选的搜索根（不存在的根在探测时自然无命中）
    seen: set[str] = set()
    unique: list[Path] = []
    for root in roots:
        marker = str(root).lower()
        if marker not in seen:
            seen.add(marker)
            unique.append(root)
    return unique


def _registry_evidence(spec: dict) -> list[str]:
    """只读枚举本机注册表中该宿主的产品根（仅 Windows；异常即无证据）。"""
    evidence: list[str] = []
    try:
        import winreg  # type: ignore[import-not-found]
    except Exception:
        return evidence
    for root_path in spec.get("registry_roots", ()):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root_path) as key:  # type: ignore[attr-defined]
                index = 0
                while True:
                    try:
                        subkey = winreg.EnumKey(key, index)  # type: ignore[attr-defined]
                    except OSError:
                        break
                    evidence.append(f"registry:{root_path}\\{subkey}")
                    index += 1
                    if index > 20:  # 只读探测取证上限，避免枚举挂起
                        break
        except OSError:
            continue
    return evidence


def _version_from_evidence(evidence: list[str]) -> str | None:
    for item in evidence:
        match = _VERSION_RE.search(item)
        if match:
            return match.group(1)
    return None


def probe_host(
    host: str,
    *,
    install_roots: list[Path] | None = None,
    registry_probe: Callable[[dict], list[str]] | None = None,
    expected_version: str | None = None,
    now: datetime | None = None,
) -> dict:
    """只读探测商业宿主是否在本机安装（不启动宿主、不验证许可证）。

    状态语义：
    - ``not_installed``：搜索根与注册表中均无该宿主可执行文件/产品根证据；
    - ``installed_unverified``：找到安装证据，但许可证/版本兼容性未核实
      （本模块从不联网验证授权，故不会据此写 ``available``）；
    - ``version_mismatch``：调用方给出 ``expected_version`` 且探测版本不一致；
    - ``not_implemented``：未知宿主名（本适配器支持域之外）。

    ``checked_at`` 默认当前 UTC；测试可注入 ``now`` 固定时间。
    ``install_roots``/``registry_probe`` 为可测试接缝，生产调用用默认真实探测。
    """
    checked_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    canonical = _canonical_host(host)
    if canonical is None:
        return {
            "status": "not_implemented",
            "host": host if isinstance(host, str) else str(host),
            "host_version": None,
            "evidence": [f"unsupported_host:{host!r}（支持域: {', '.join(sorted(HOSTS))}）"],
            "checked_at": checked_at,
        }
    spec = HOSTS[canonical]
    evidence: list[str] = []
    roots = [Path(r) for r in (install_roots if install_roots is not None else _default_install_roots())]

    # 1) 安装目录证据：根下按 glob 找目录，再在找到的目录（深度有限）中找可执行文件
    found_exe: Path | None = None
    for root in roots:
        if not root.is_dir():
            continue
        for pattern in spec["install_globs"]:
            try:
                candidates = sorted(root.glob(pattern))
            except OSError:
                continue
            for cand in candidates:
                if cand.is_dir():
                    evidence.append(f"install_dir:{cand}")
                elif cand.is_file() and cand.name in spec["executables"]:
                    evidence.append(f"executable:{cand}")
                    found_exe = cand
        if found_exe is None:
            # 直接在根下有限深度找可执行文件（避免全盘深扫：深度上限 4）
            queue: list[tuple[Path, int]] = [(root, 0)]
            visited = 0
            while queue and visited < 500:
                current, depth = queue.pop(0)
                visited += 1
                try:
                    children = sorted(current.iterdir())
                except OSError:
                    continue
                for child in children:
                    if child.is_file() and child.name in spec["executables"]:
                        found_exe = child
                        evidence.append(f"executable:{child}")
                        break
                    if child.is_dir() and depth < 4:
                        queue.append((child, depth + 1))
                if found_exe is not None:
                    break

    # 2) 注册表只读证据
    reg_evidence = (registry_probe(spec) if registry_probe is not None else _registry_evidence(spec)) or []
    evidence.extend(reg_evidence)

    evidence = list(dict.fromkeys(evidence))  # 多个 glob 命中同一目录时去重
    host_version = _version_from_evidence(evidence)
    if found_exe is None and not evidence:
        return {
            "status": "not_installed",
            "host": canonical,
            "display_name": spec["display_name"],
            "host_version": None,
            "evidence": evidence,
            "checked_at": checked_at,
            "license_status": "unverified",
            "note": "未在默认安装根/注册表中发现该宿主；未启动任何程序，未验证授权",
        }
    if expected_version is not None and host_version is not None and host_version != str(expected_version):
        return {
            "status": "version_mismatch",
            "host": canonical,
            "display_name": spec["display_name"],
            "host_version": host_version,
            "expected_version": str(expected_version),
            "evidence": evidence,
            "checked_at": checked_at,
            "license_status": "unverified",
        }
    # 找到安装证据：授权从未核实，状态止于 installed_unverified（不写 available）
    return {
        "status": "installed_unverified",
        "host": canonical,
        "display_name": spec["display_name"],
        "host_version": host_version,
        "evidence": evidence,
        "checked_at": checked_at,
        "license_status": "unverified",
        "note": "已发现安装证据，但未启动宿主、未验证许可证，不宣称可用",
    }


def probe_all_hosts(**kwargs) -> list[dict]:
    """逐个探测已登记宿主（顺序固定：revit/sketchup/3ds_max/navisworks）。"""
    return [probe_host(name, **kwargs) for name in ("revit", "sketchup", "3ds_max", "navisworks")]


def navisworks_plugin_contract() -> dict:
    """Navisworks 插件事务契约（只维护契约，不在 Python 层伪造 .NET 插件）。"""
    return {
        "host": "navisworks",
        "status": "not_implemented",
        "reason": "Navisworks 插件为宿主内 .NET 程序，须按 Navisworks 大版本在 .NET 环境自编译并在目标宿主验证；Python 层不生成/不伪造插件二进制",
        "transaction_stages": [
            "resolve: 锁定宿主大版本与目标集合（COM 句柄/文件集清单含哈希）",
            "clash_test: 在宿主内由已签名插件执行碰撞测试",
            "export_results: 仅导出结果表（JSON/CSV）回 TenderBlueprint 对账",
            "cleanup: 事务失败整体回滚，不写半成品 NWD",
        ],
        "version_gate": "插件构建版本必须与宿主大版本一致，不一致时探针状态为 version_mismatch 并拒绝执行",
        "python_side_guarantees": [
            "不写 .nwd 原生文件",
            "不以转换文件冒充 Navisworks 原生工作区",
            "开放格式替代导出须标注 generated_by=TenderBlueprint 且 native_compatibility_claimed=false",
        ],
    }


def _check_not_native(path: Path) -> None:
    ext = path.suffix.lower()
    if ext in NATIVE_COMMERCIAL_EXTENSIONS:
        raise CommercialAdapterError(
            "native_format_not_supported",
            f"{ext} 为商业宿主原生格式，本适配器明确不支持写入（不落盘、不改扩展名冒充）。"
            "如需交换请使用 PLY/XYZ 开放格式，并标注为 TenderBlueprint 生成的开放格式导出。",
            {"extension": ext},
        )


def export_open_format(data_or_points, output_path, *, format: str | None = None) -> dict:
    """导出开放格式点云（当前仅 PLY/XYZ，Open3D 写出）。

    - 报告恒含 ``generated_by=TenderBlueprint``、``is_native_source_format=False``、
      ``native_compatibility_claimed=False``。
    - RVT/SKP/MAX/NWD/DWG 申请直接拒绝且不创建文件。
    - IFC/GLB 申请显式拒绝（``not_implemented``）：点云→IFC 无模型语义可写，
      点云→GLB 需网格化（trimesh/Phase 13)，本适配器不假装支持。
    """
    out = Path(output_path)
    _check_not_native(out)
    fmt = (format or out.suffix.lstrip(".")).lower()
    if fmt in ("ifc", "glb", "gltf", "step", "stp"):
        raise CommercialAdapterError(
            "not_implemented",
            f"开放格式 {fmt} 的点云导出在本适配器未实现（IFC 需模型语义管线、GLB 需网格化），"
            "不以空文件/改名冒充；当前只支持 PLY/XYZ 点云开放格式导出",
            {"format": fmt},
        )
    if fmt not in ("ply", "xyz"):
        raise CommercialAdapterError(
            "unsupported_format",
            f"不支持的导出格式 {fmt!r}：仅支持 ply/xyz 开放格式",
            {"format": fmt, "supported": ["ply", "xyz"]},
        )
    if out.suffix.lower() not in (".ply", ".xyz"):
        raise CommercialAdapterError(
            "unsupported_format",
            f"输出路径扩展名 {out.suffix!r} 与请求格式 {fmt} 不一致，拒绝落盘",
            {"extension": out.suffix.lower(), "format": fmt},
        )

    # 延迟导入点云依赖（未装 extra 时给出稳定错误码）
    try:
        import open3d as o3d
    except ImportError as exc:
        raise CommercialAdapterError(
            "backend_missing",
            f"open3d 未安装，无法导出 {fmt}（请安装 pointcloud extra）: {exc}",
        ) from exc
    from ..pointcloud.stats import as_points

    arr = as_points(data_or_points)
    suffix = out.suffix.lower()
    if suffix != f".{fmt}":
        raise CommercialAdapterError(
            "unsupported_format",
            f"输出路径扩展名 {suffix} 与请求格式 {fmt} 不一致，拒绝落盘",
            {"extension": suffix, "format": fmt},
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(arr)
    ok = bool(o3d.io.write_point_cloud(str(out), pcd))
    if not ok or not out.is_file() or out.stat().st_size == 0:
        raise CommercialAdapterError(
            "export_failed", f"Open3D 写出 {fmt} 失败: {out}", {"output_path": str(out)}
        )
    return {
        "output_path": str(out),
        "format": fmt,
        "generated_by": "TenderBlueprint",
        "is_native_source_format": False,
        "native_compatibility_claimed": False,
        "host_required": False,
        "point_count": int(arr.shape[0]),
        "file_bytes": int(out.stat().st_size),
        "backend": "open3d",
    }
