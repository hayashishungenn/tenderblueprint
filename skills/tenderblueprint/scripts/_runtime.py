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
    """返回 ('exec', 路径) 或 ('import', 'tenderblueprint.cli'/'tenderblueprint.skill')。"""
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
