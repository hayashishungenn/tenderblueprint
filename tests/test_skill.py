"""技能入口与引用文件完整性测试（不依赖 YAML 库）。"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "skills" / "tenderblueprint"
SKILL_MD = SKILL_DIR / "SKILL.md"


def frontmatter(text: str) -> str:
    match = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
    assert match, "SKILL.md 缺少 frontmatter"
    return match.group(1)


def test_skill_frontmatter_name_matches_directory() -> None:
    text = SKILL_MD.read_text(encoding="utf-8")
    fm = frontmatter(text)
    name = re.search(r"^name:\s*(\S+)\s*$", fm, re.MULTILINE)
    assert name and name.group(1) == SKILL_DIR.name


def test_skill_description_is_triggerable() -> None:
    text = SKILL_MD.read_text(encoding="utf-8")
    fm = frontmatter(text)
    desc = re.search(r"^description:\s*(.+)$", fm, re.MULTILINE)
    assert desc and len(desc.group(1)) >= 40
    assert "技术标" in desc.group(1)


def test_referenced_files_exist() -> None:
    text = SKILL_MD.read_text(encoding="utf-8")
    refs = re.findall(r"`(references/[^`]+\.md)`", text)
    assert refs, "SKILL.md 未列出 references"
    for rel in refs:
        assert (SKILL_DIR / rel).is_file(), f"缺少引用文件: {rel}"


def test_references_have_no_placeholder_markers() -> None:
    for path in (SKILL_DIR / "references").glob("*.md"):
        text = path.read_text(encoding="utf-8")
        assert "TODO" not in text
        assert len(text) > 300
