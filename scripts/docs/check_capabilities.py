#!/usr/bin/env python3
"""校验 README / AGENTS / SKILL 中的 CLI 数量与命令清单与实际 parser 一致。

以 src/tenderblueprint/cli.py 的 build_parser() 为准，检查：
- README.md 声称的命令数（中文「已实现 N 个命令」与英文「N commands」）；
- AGENTS.md 的「CLI 十八命令」类表述；
- skills/tenderblueprint/SKILL.md 中 CLI 段实际列出的命令集合。

仅使用标准库；以仓库根目录（脚本所在目录的 parents[2]）为基准定位文件。
退出码 0 表示一致，1 表示不一致，2 表示文件缺失或解析失败。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"

CN_NUMERALS = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
    "十一": 11, "十二": 12, "十三": 13, "十四": 14, "十五": 15,
    "十六": 16, "十七": 17, "十八": 18, "十九": 19, "二十": 20,
}


def parser_commands() -> list[str]:
    """从 cli.build_parser() 提取子命令列表。"""
    sys.path.insert(0, str(SRC))
    from tenderblueprint.cli import build_parser  # noqa: E402

    parser = build_parser()
    for action in parser._actions:  # noqa: SLF001 - argparse 内部结构
        choices = getattr(action, "choices", None)
        if choices:
            return list(choices)
    raise RuntimeError("未在 parser 中找到子命令")


def read(rel: str) -> str:
    path = ROOT / rel
    if not path.is_file():
        print(f"缺失文件: {path}")
        raise SystemExit(2)
    return path.read_text(encoding="utf-8")


def check_count(label: str, declared: int, actual: list[str], errors: list[str]) -> None:
    ok = declared == len(actual)
    print(f"[{'PASS' if ok else 'FAIL'}] {label}: 声称 {declared}，parser 实际 {len(actual)}")
    if not ok:
        errors.append(f"{label}: 声称 {declared} != 实际 {len(actual)}")


def main() -> int:
    # Windows pwsh 默认 stdout 为 cp1252，打印中文会 UnicodeEncodeError（S01）；
    # 显式 UTF-8 输出与源文件编码一致。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass
    errors: list[str] = []
    try:
        actual = parser_commands()
    except Exception as exc:  # noqa: BLE001 - 报告后退出
        print(f"无法读取 parser 命令: {exc}")
        return 2
    print(f"parser 命令 ({len(actual)}): {', '.join(actual)}")

    readme = read("README.md")
    for m in re.finditer(r"已实现\s*(\d+)\s*个命令", readme):
        check_count("README 中文命令数", int(m.group(1)), actual, errors)
    for m in re.finditer(r"\((\d+)\s+commands\)", readme):
        check_count("README 英文命令数", int(m.group(1)), actual, errors)

    agents = read("AGENTS.md")
    for m in re.finditer(r"CLI\s*([一二三四五六七八九十]+|\d+)\s*命令", agents):
        token = m.group(1)
        declared = CN_NUMERALS.get(token, int(token) if token.isdigit() else -1)
        check_count("AGENTS CLI 命令数", declared, actual, errors)

    # Skills-first：SKILL.md 只保留路由，完整命令清单在 references/core/tool-usage.md。
    # 两处合并检查，避免把命令表重新塞回主 Skill。
    skill = read("skills/tenderblueprint/SKILL.md")
    tool_usage = read("skills/tenderblueprint/references/core/tool-usage.md")
    listed = []
    for text in (skill, tool_usage):
        for m in re.finditer(r"(?:uv run )?tenderblueprint[ 	]+([a-z][a-z-]*)", text):
            cmd = m.group(1)
            if cmd not in listed:
                listed.append(cmd)
    for m in re.finditer(r"^\|\s*`([a-z][a-z-]*)", tool_usage, re.M):
        cmd = m.group(1)
        if cmd not in listed:
            listed.append(cmd)
    missing = [c for c in actual if c not in listed]
    extra = [c for c in listed if c not in actual]
    ok = not missing and not extra
    print(
        f"[{'PASS' if ok else 'FAIL'}] SKILL.md + tool-usage.md 命令清单: 列出 {len(listed)} 个"
    )
    if missing:
        print(f"  命令清单缺少: {', '.join(missing)}")
        errors.append(f"SKILL/tool-usage 缺少命令: {missing}")
    if extra:
        print(f"  命令清单多余: {', '.join(extra)}")
        errors.append(f"SKILL/tool-usage 多余命令: {extra}")

    registry = read("docs/capability-registry.md")
    absent = [c for c in actual if f"`{c}`" not in registry and f"`{c} --" not in registry and f" `{c}`" not in registry and c not in registry]
    ok = not absent
    print(f"[{'PASS' if ok else 'FAIL'}] capability-registry 覆盖全部命令")
    if absent:
        print(f"  未登记: {', '.join(absent)}")
        errors.append(f"capability-registry 未登记: {absent}")

    # 计算器数量口径：以注册表实际数量为准，核对手册登记一致（不写死绝对值，避免新增计算器后再次漂移）。
    try:
        sys.path.insert(0, str(ROOT / "src"))
        from tenderblueprint.engineering.calc.registry import list_calculators

        calc_count = len(list_calculators())
    except Exception as exc:  # noqa: BLE001
        calc_count = -1
        print(f"[FAIL] 计算器清单读取失败: {exc}")
        errors.append(f"计算器清单读取失败: {exc}")
    if calc_count >= 0:
        expected = f"{calc_count} 计算器"
        calc_docs = {
            "tool-usage.md": tool_usage,
            "engineering-calculations.md": read(
                "skills/tenderblueprint/references/engineering/engineering-calculations.md"
            ),
            "SKILL.md": skill,
            "disciplines/index.md": read(
                "skills/tenderblueprint/references/disciplines/index.md"
            ),
        }
        missing_docs = [name for name, text in calc_docs.items() if expected not in text]
        ok = not missing_docs
        print(f"[{'PASS' if ok else 'FAIL'}] 计算器数量口径: 注册表 {calc_count}，手册登记「{expected}」")
        if missing_docs:
            errors.append(f"以下手册未登记 {expected}: {', '.join(missing_docs)}")

    if errors:
        print("\n不一致:")
        for e in errors:
            print(f"  - {e}")
        return 1
    print("\n校验通过：README / AGENTS / SKILL / capability-registry 与 parser 一致。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
