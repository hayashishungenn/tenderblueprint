"""包内资源定位：源码树与 wheel 安装两套路径。

wheel 构建通过 hatch force-include 把 schemas/templates/skills 放到
``tenderblueprint/`` 包内；源码运行时仍在仓库根目录。优先包内资源，
不存在时回退仓库根，避免依赖当前工作目录。
"""

from __future__ import annotations

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
SOURCE_ROOT = PACKAGE_ROOT.parents[1]


def resource_root(name: str) -> Path:
    packaged = PACKAGE_ROOT / name
    if packaged.is_dir():
        return packaged
    return SOURCE_ROOT / name
