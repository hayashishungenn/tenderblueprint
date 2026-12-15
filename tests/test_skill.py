"""技能入口与引用文件完整性测试（不依赖 YAML 库）。"""

from __future__ import annotations

import re
import subprocess
import sys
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


def test_skill_is_compact() -> None:
    text = SKILL_MD.read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 160


def test_referenced_files_exist() -> None:
    text = SKILL_MD.read_text(encoding="utf-8")
    refs = re.findall(r"`(references/[^`]+\.md)`", text)
    assert refs, "SKILL.md 未列出 references"
    for rel in refs:
        assert (SKILL_DIR / rel).is_file(), f"缺少引用文件: {rel}"


def test_references_have_no_placeholder_markers() -> None:
    for path in (SKILL_DIR / "references").rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        assert "TODO" not in text
        assert len(text) > 300


def test_no_orphan_reference_files() -> None:
    skill_text = SKILL_MD.read_text(encoding="utf-8")
    index_path = SKILL_DIR / "references" / "disciplines" / "index.md"
    index_text = index_path.read_text(encoding="utf-8") if index_path.is_file() else ""
    orphans = []
    for path in (SKILL_DIR / "references").rglob("*.md"):
        rel = path.relative_to(SKILL_DIR).as_posix()
        if rel not in skill_text and rel not in index_text:
            orphans.append(rel)
    assert not orphans, f"孤儿参考手册（未被 SKILL.md 或 disciplines/index.md 索引）: {orphans}"


def test_skill_has_no_out_of_repo_dead_links() -> None:
    text = SKILL_MD.read_text(encoding="utf-8")
    assert "`docs/" not in text
    assert "`examples/" not in text
    assert "`src/" not in text


def test_runtime_locator_has_no_cwd_probe() -> None:
    runtime = (SKILL_DIR / "scripts" / "_runtime.py").read_text(encoding="utf-8")
    assert "Path.cwd()" not in runtime
    assert "cwd()" not in runtime


def test_entry_scripts_run_in_isolated_dir(tmp_path) -> None:
    for name in ("run_tenderblueprint.py", "s48_entry.py", "reflib.py"):
        script = SKILL_DIR / "scripts" / name
        assert script.is_file(), f"缺少入口脚本: {name}"
    # reflib 在隔离目录无运行时时应以退出码 2 结束（输出结构化 JSON），不崩溃不假装成功；
    # 已安装环境下 init-config 会写本机私有配置，故只验 --help 路径可运行。
    proc = subprocess.run(
        [sys.executable, str(SKILL_DIR / "scripts" / "reflib.py"), "--help"],
        cwd=str(tmp_path), capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert proc.returncode == 0, proc.stderr[-1500:]
    assert "init-config" in proc.stdout
