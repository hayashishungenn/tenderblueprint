"""包内资源定位：wheel 与源码树两套路径，与当前工作目录无关。

资源名是单个顶层目录名（``schemas`` / ``templates`` / ``skills`` /
``scripts``）。定位顺序：

1. 包内资源：wheel 通过 hatch force-include 把顶层目录放到包内
   （如 ``tenderblueprint/schemas``、``tenderblueprint/skills``），
   ``PACKAGE_ROOT / name`` 存在目录时优先返回；
2. 源码回退：源码布局为 ``<repo>/src/tenderblueprint``，包根的父上两级即仓库
   根，返回 ``<repo>/name``；
3. 两处都不存在时抛 ``FileNotFoundError`` 并列出查过的路径，禁止返回
   不存在的路径让上层在深处以晦涩错误失败。

``skill_root()`` 返回 Skill 目录本体（含 ``SKILL.md`` 与 ``references/``），
并校验其 frontmatter 版本与包版本一致；版本或文件缺失时显式报错。
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath, PureWindowsPath

PACKAGE_ROOT = Path(__file__).resolve().parent
# 兼容别名：源码布局下为仓库根；wheel 下为包目录本身，仅作历史命名保留。
SOURCE_ROOT = PACKAGE_ROOT.parents[1] if len(PACKAGE_ROOT.parents) > 1 else PACKAGE_ROOT

_VERSION_RE = re.compile(r'^\s+version:\s*"?([^"\s]+)"?', re.MULTILINE)
_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n", re.DOTALL)


def _frontmatter_version(text: str) -> str | None:
    """仅在 SKILL.md 开头 YAML frontmatter 区块内解析 version，避免误匹配正文。"""
    block = _FRONTMATTER_RE.match(text)
    if block is None:
        return None
    match = _VERSION_RE.search(block.group(1))
    return match.group(1) if match else None


def _validate_name(name: object) -> str:
    """资源名只允许单个安全路径组件，拒绝绝对路径、盘符与穿越。"""
    if not isinstance(name, str) or not name or name != name.strip():
        raise ValueError(f"资源名非法: {name!r}")
    if (
        name in (".", "..")
        or "/" in name
        or "\\" in name
        or PureWindowsPath(name).drive
        or PureWindowsPath(name).is_absolute()
        or PurePosixPath(name).is_absolute()
    ):
        raise ValueError(f"资源名非法（只允许单个顶层目录名）: {name!r}")
    return name


def resource_root(name: str) -> Path:
    """返回顶层资源目录（schemas/templates/skills/scripts）。"""
    _validate_name(name)
    packaged = PACKAGE_ROOT / name
    if packaged.is_dir():
        return packaged
    parents = PACKAGE_ROOT.parents
    source = (parents[1] / name) if len(parents) > 1 else PACKAGE_ROOT / name
    if source.is_dir():
        return source
    raise FileNotFoundError(
        f"资源根不存在: {name}（已查包内 {packaged} 与源码 {source}）；"
        "请安装包含该资源的 wheel，或在源码仓库内运行"
    )


def skill_root(verify_version: bool = True) -> Path:
    """返回 Skill 目录本体，并按需校验 SKILL.md 版本与包版本一致。"""
    from . import __version__

    root = resource_root("skills")
    candidates = [root / "tenderblueprint", root]
    for candidate in candidates:
        skill_md = candidate / "SKILL.md"
        if skill_md.is_file():
            if verify_version:
                text = skill_md.read_text(encoding="utf-8")
                version = _frontmatter_version(text)
                if version is None:
                    raise RuntimeError(
                        f"SKILL.md 缺少版本字段，无法校验版本: {skill_md}"
                    )
                if version != __version__:
                    raise RuntimeError(
                        f"Skill 版本 {version} 与运行时版本 {__version__} "
                        f"不一致: {skill_md}；请重新安装同版本 Skill 与运行时"
                    )
            return candidate
    raise FileNotFoundError(
        f"Skill 根目录缺 SKILL.md（已查 {candidates[0]} 与 {candidates[1]}）"
    )


__all__ = ["PACKAGE_ROOT", "SOURCE_ROOT", "resource_root", "skill_root"]
