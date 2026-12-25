"""T08 合成暖通基准：双模式真实构建、页数范围、关键文本与页码索引一致。

合成数据，未获真实项目授权；正式 export 不在本测试范围（无人工逐页视觉审核）。
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.workflow.state import init_project, mark_owned_directory

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "examples" / "benchmark-hvac"
SCRIPT = ROOT / "scripts" / "e2e" / "run_benchmark_hvac.py"


def _typst_has_font(family: str) -> bool:
    exe = shutil.which("typst")
    if exe is None:
        return False
    try:
        proc = subprocess.run(
            [exe, "fonts"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except Exception:
        return False
    return proc.returncode == 0 and family in (proc.stdout or "")


def _benchmark_fonts_available() -> bool:
    """示例配置声明的字体须全部可用（断言双模式 blockers=False）。

    原仓库配置为 SimSun/SimHei 与 Source Han Sans；CI compile job 的临时
    副本将配置适配为 Noto CJK（见 ci.yml），此时按适配后配置判断。
    """
    doc_config = json.loads(
        (BENCH / "data" / "document_config.json").read_text(encoding="utf-8")
    )
    vis_config = json.loads(
        (BENCH / "data" / "visual_config.json").read_text(encoding="utf-8")
    )
    families = {
        doc_config.get("font_body") or "SimSun",
        doc_config.get("font_heading") or "SimHei",
        vis_config.get("font_family") or "Source Han Sans",
    }
    return all(_typst_has_font(family) for family in families)


NEEDS_BENCHMARK_FONTS = pytest.mark.skipif(
    not _benchmark_fonts_available(),
    reason="需要示例配置字体（SimSun/SimHei/Source Han Sans 或 CI 适配的 Noto CJK）",
)
NEEDS_PDFTOTEXT = pytest.mark.skipif(
    shutil.which("pdftotext") is None and importlib.util.find_spec("pdfplumber") is None,
    reason="需要 pdftotext -bbox 或 pdfplumber 词框后端做 PDF 排版几何复核（S60.1）",
)


def _load_script_module():
    spec = importlib.util.spec_from_file_location("run_benchmark_hvac", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_benchmark_static_contract() -> None:
    readme = (BENCH / "README.md").read_text(encoding="utf-8")
    assert "合成数据，未获真实项目授权" in readme
    assert "不冒充真实工程验收" in readme

    doc_config = json.loads((BENCH / "data" / "document_config.json").read_text(encoding="utf-8"))
    assert doc_config["chapters"][0]["id"] == "ch1"
    assert doc_config["max_pages"] == 20
    assert "合成基准" in doc_config["title"] + doc_config["subtitle"]

    vis_config = json.loads((BENCH / "data" / "visual_config.json").read_text(encoding="utf-8"))
    assert 10 <= len(vis_config["pages"]) <= 15
    for page in vis_config["pages"]:
        assert (BENCH / page["path"]).is_file(), page["path"]

    chapter = (BENCH / "chapters" / "01.typ").read_text(encoding="utf-8")
    for needle in ("工程概况与改造范围", "21,600", "280", "482",
                   "186 台", "合成基准", "合成数据"):
        assert needle in chapter, needle
    # 不编造规范条号：章节源不出现标准编号式写法
    assert not re.search(r"\b(GB|JGJ|CJJ)\s?\d", chapter)

    blocks = json.loads((BENCH / "data" / "content_blocks.json").read_text(encoding="utf-8"))
    assert blocks[0]["block_id"] == "block-1"
    assert blocks[0]["criterion_ids"] == ["crit-1"]


def test_materialize_project_refuses_unowned_existing_directory(tmp_path) -> None:
    # R01 入口级：无归属标记的既有目录不得被物化清理删除。
    module = _load_script_module()
    allowed_base = tmp_path / "cache"
    allowed_base.mkdir()
    existing = allowed_base / "project"
    existing.mkdir()
    sentinel = existing / "sentinel.txt"
    sentinel.write_text("keep-me\n", encoding="utf-8")
    try:
        module.materialize_project(existing)
    except Exception as exc:
        assert "unsafe_cleanup" in str(exc) or "拒绝" in str(exc) or "归属" in str(exc), exc
    else:
        raise AssertionError("无归属标记的既有目录被物化清理，哨兵应保持不变")
    assert sentinel.read_text(encoding="utf-8") == "keep-me\n"


def test_benchmark_publish_move_failure_restores_old_and_keeps_staging(tmp_path, monkeypatch) -> None:
    # S22d P1-1：暖通基准同一发布原语 —— 暂存改名失败时旧版与手工
    # 文件完整恢复，暂存保留，无 .bak- 残留。
    module = _load_script_module()
    dest = tmp_path / "cache" / "project"
    dest.parent.mkdir(parents=True)
    init_project(dest, name="基准发布失败旧版")
    mark_owned_directory(dest)
    manual = dest / "manual-note.txt"
    manual.write_text("手工文件保留\n", encoding="utf-8")

    staging = dest.parent / ".project.staging-bench01"
    staging.mkdir(parents=True)
    mark_owned_directory(staging)
    (staging / "new-output.txt").write_text("新产物\n", encoding="utf-8")

    real_move = shutil.move

    def _move_boom(src, dst, *args, **kwargs):
        if ".staging-" in str(src):
            raise OSError("合成发布失败：基准暂存改名失败")
        return real_move(src, dst, *args, **kwargs)

    monkeypatch.setattr(module.shutil, "move", _move_boom)
    with pytest.raises(OSError, match="合成发布失败"):
        module._publish_staging(staging, dest)
    assert manual.read_text(encoding="utf-8") == "手工文件保留\n"
    assert (dest / "project-state.json").is_file()
    assert not (dest / "new-output.txt").exists()
    assert (staging / "new-output.txt").read_text(encoding="utf-8") == "新产物\n"
    assert not list(dest.parent.glob("project.bak-*"))


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
@NEEDS_BENCHMARK_FONTS
@NEEDS_PDFTOTEXT
def test_benchmark_dual_mode_build(tmp_path) -> None:
    module = _load_script_module()
    project = module.materialize_project(tmp_path / "proj")

    steps = [
        ["init", "--project", str(project), "--name", "T08 合成暖通基准"],
        ["plan", "--project", str(project)],
        ["draw", "--project", str(project)],
        ["build", "--project", str(project), "--mode", "document"],
    ]
    for step in steps:
        assert main(step) == 0, step

    from tenderblueprint.typesetting.visual import build_visual
    build_visual(project)
    summary = module.verify_project(project)
    assert summary["synthetic"] is True
    assert 12 <= summary["document"]["pages"] <= 20
    assert 10 <= summary["visual"]["pages"] <= 15
    assert summary["document"]["blockers"] is False
    assert summary["visual"]["blockers"] is False
    assert summary["block_page_index"][0]["page"] == (
        summary["document_page_index"][0]["start_page"])

    assert (project / "build" / "document" / "main.pdf").is_file()
    assert (project / "build" / "visual" / "main.pdf").is_file()
    assert (project / "build" / "document" / "page-index.json").is_file()
    assert (project / "build" / "document" / "block-page-index.json").is_file()
    assert (project / "plans" / "gantt.svg").is_file()
    assert (project / "plans" / "network.svg").is_file()
