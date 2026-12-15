#!/usr/bin/env python3
"""技能内置脚本共用运行时定位（S56.1）。

定位优先级：``TENDERBLUEPRINT_BIN`` -> PATH 上的 ``tenderblueprint``
-> 当前 Python 已安装包 -> ``uv/tools/tenderblueprint/.../site-packages``
-> ``TENDERBLUEPRINT_SRC``。严禁探测当前工作目录下的源码树，避免
不可信投标目录通过同名目录劫持代码执行。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

INSTALL_GUIDANCE = (
    "未找到 TenderBlueprint 运行时。安装办法（二选一）："
    "1. 安装 wheel：pip install tenderblueprint"
    "（或从项目构建 dist/*.whl 后 pip install 该文件），"
    "安装完成后 PATH 上会出现 tenderblueprint 命令；"
    "2. 在源码仓库内使用仓库虚拟环境入口运行同一命令。"
    "也可设置 TENDERBLUEPRINT_BIN 指向 tenderblueprint 可执行文件，"
    "或设置 TENDERBLUEPRINT_SRC 指向含 tenderblueprint 包的 src 目录。"
    "安装后可用 tenderblueprint doctor --json 验证。"
)


def configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def emit_runtime_error() -> int:
    print(
        json.dumps(
            {
                "error": "runtime_not_found",
                "message": INSTALL_GUIDANCE,
                "exit_code": 2,
            },
            ensure_ascii=False,
        ),
        file=sys.stderr,
    )
    return 2


def resolve_runtime() -> tuple[str, str] | None:
    """返回 ('exec', 路径) 或 ('import', 'tenderblueprint.cli'/'tenderblueprint.skill')。

    优先级：显式 ``TENDERBLUEPRINT_BIN`` -> PATH 上的 ``tenderblueprint``
    -> 当前 Python 已安装包 -> uv tool site-packages -> ``TENDERBLUEPRINT_SRC``。
    """
    env_bin = os.environ.get("TENDERBLUEPRINT_BIN")
    if env_bin:
        candidate = Path(env_bin).expanduser()
        if candidate.is_file():
            return ("exec", str(candidate))
        found = shutil.which(env_bin)
        if found:
            return ("exec", found)
    found = shutil.which("tenderblueprint")
    if found:
        return ("exec", found)
    try:
        import tenderblueprint.cli  # noqa: F401
    except Exception:
        pass
    else:
        return ("import", "tenderblueprint.cli")
    # 当前 Python 已安装包的 tenderblueprint.skill 也可用作定位成功；
    # 具体入口模块 import 失败由调用方按运行时缺失处理。
    if ensure_package_importable("tenderblueprint.skill"):
        return ("import", "tenderblueprint.skill")
    if ensure_package_importable("tenderblueprint.reflib"):
        return ("import", "tenderblueprint.reflib")
    return None


def select_runtime(target_module: str | None = None) -> tuple[str, str, str] | None:
    """统一运行时选择（S61.2）：四入口共用同一决策，避免混用两环境包。

    返回 ``(kind, target, source)``，定位不到返回 ``None``。优先级：
    显式 ``TENDERBLUEPRINT_BIN`` -> PATH -> 当前解释器可导入包
    -> uv tool site-packages -> ``TENDERBLUEPRINT_SRC``。
    ``target_module`` 为意图/参考库入口模块名；当选定 exec 时调用方
    必须经子进程转发，禁止在当前解释器导入另一套包。

    转发子进程会设置 ``TENDERBLUEPRINT_FORCE_IMPORT=1``：此时跳过
    BIN/PATH 的 exec 选择，直接走 import 分支，避免递归转发。
    """
    if os.environ.get("TENDERBLUEPRINT_FORCE_IMPORT") == "1":
        wanted = target_module or "tenderblueprint.cli"
        if ensure_package_importable(wanted):
            return ("import", wanted, "imported")
        if ensure_package_importable("tenderblueprint.cli"):
            return ("import", "tenderblueprint.cli", "imported")
        return None
    env_bin = os.environ.get("TENDERBLUEPRINT_BIN")
    if env_bin:
        candidate = Path(env_bin).expanduser()
        if candidate.is_file():
            return ("exec", str(candidate), "env_bin")
        found = shutil.which(env_bin)
        if found:
            return ("exec", found, "env_bin")
    found = shutil.which("tenderblueprint")
    if found:
        return ("exec", found, "path")
    # 当前解释器已安装包（经 ensure_package_importable 含 uv tool/SRC 回退）。
    wanted = target_module or "tenderblueprint.cli"
    if ensure_package_importable(wanted):
        return ("import", wanted, "imported")
    if ensure_package_importable("tenderblueprint.cli"):
        return ("import", "tenderblueprint.cli", "imported")
    return None


def run_via_selected_runtime(
    selected: tuple[str, str, str],
    argv: list[str],
    *,
    exec_argv: list[str] | None = None,
) -> int:
    """按选定运行时执行并透传退出码；exec 时经子进程转发，禁止混包导入。"""
    kind, target, _source = selected
    if kind == "exec":
        call_argv = list(exec_argv) if exec_argv is not None else [target, *argv]
        try:
            completed = subprocess.run(call_argv, check=False)
        except OSError as exc:
            print(f"无法启动 TenderBlueprint 运行时: {target}: {exc}", file=sys.stderr)
            print(INSTALL_GUIDANCE, file=sys.stderr)
            return 2
        return completed.returncode
    # import 模式：只导入选定模块，args 已由各入口解析完毕的本进程调用在入口内完成。
    raise RuntimeError("run_via_selected_runtime 仅用于 exec 转发；import 模式由入口本进程调用")


def _uv_tool_site_packages() -> list[Path]:
    roots: list[Path] = []
    env_tool = os.environ.get("UV_TOOL_DIR")
    if env_tool:
        roots.append(Path(env_tool).expanduser())
    for key in ("LOCALAPPDATA", "APPDATA"):
        value = os.environ.get(key)
        if value:
            roots.append(Path(value) / "uv" / "tools")
    roots.append(Path.home() / ".local" / "share" / "uv" / "tools")
    out: list[Path] = []
    for root in roots:
        out.extend(root.glob("tenderblueprint/Lib/site-packages"))
        out.extend(root.glob("tenderblueprint/lib/python*/site-packages"))
    return out


def ensure_package_importable(module: str = "tenderblueprint") -> bool:
    """确保指定包模块可导入；必要时把 uv tool / TENDERBLUEPRINT_SRC 加入 sys.path。"""
    try:
        __import__(module)
        return True
    except Exception:
        pass
    candidates: list[Path] = []
    candidates.extend(_uv_tool_site_packages())
    env_src = os.environ.get("TENDERBLUEPRINT_SRC")
    if env_src:
        candidates.append(Path(env_src).expanduser())
    for cand in candidates:
        if not (cand / "tenderblueprint").is_dir():
            continue
        text = str(cand)
        if text not in sys.path:
            sys.path.insert(0, text)
        try:
            __import__(module)
            return True
        except Exception:
            continue
    return False


def ensure_runtime() -> bool:
    """任一入口模块可导入即视为运行时可用。"""
    if ensure_package_importable("tenderblueprint.cli"):
        return True
    if ensure_package_importable("tenderblueprint.skill"):
        return True
    if ensure_package_importable("tenderblueprint.reflib"):
        return True
    return False
