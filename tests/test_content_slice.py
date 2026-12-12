"""S06 数据驱动双模式正文切片：真实构建、变参一致性与合成边界。"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "e2e" / "run_content_slice.py"
HVAC = ROOT / "examples" / "flow-hvac"


def _load_script():
    spec = importlib.util.spec_from_file_location("run_content_slice", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _typst_has_font(family: str) -> bool:
    exe = shutil.which("typst")
    if exe is None:
        return False
    import subprocess

    proc = subprocess.run(
        [exe, "fonts"], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    return proc.returncode == 0 and family in (proc.stdout or "")


NEEDS_BUILD = pytest.mark.skipif(
    shutil.which("typst") is None
    or shutil.which("pdftotext") is None
    or not (_typst_has_font("SimSun") and _typst_has_font("SimHei")),
    reason="需要 typst、pdftotext(Poppler) 与 SimSun/SimHei 做真实双模式构建",
)


def test_briefs_are_synthetic_and_complete() -> None:
    for case in ("flow-hvac", "flow-building-renovation"):
        brief = json.loads(
            (ROOT / "examples" / case / "content-brief.json").read_text(encoding="utf-8")
        )
        assert brief["synthetic"] is True and brief["draft"] is True
        assert brief["formal_delivery"] is False
        assert brief["chapters"] and brief["pages"]
        assert brief["scoring_items"], case
        total = sum(item["weight"] for item in brief["scoring_items"])
        assert total == 100, (case, total)
        for item in brief["scoring_items"]:
            assert item["responds_in"] and item["evidence"], item


def test_generated_sources_have_no_fabricated_standard_numbers() -> None:
    script = SCRIPT.read_text(encoding="utf-8")
    # 生成器本身不写标准号；如需规范引用，只能来自已核实来源。
    assert not re.search(r"\b(GB|JGJ|CJJ)\s?\d", script)


def test_materialize_refuses_unowned_existing_and_user_dir(tmp_path) -> None:
    # R01 入口级：无归属标记的既有目录、宿主用户目录都不得被物化清理删除。
    module = _load_script()
    allowed_base = tmp_path / "cache"
    allowed_base.mkdir()
    existing = allowed_base / "proj"
    existing.mkdir()
    sentinel = existing / "sentinel.txt"
    sentinel.write_text("keep-me\n", encoding="utf-8")
    try:
        module.materialize("flow-hvac", existing)
    except Exception as exc:
        assert "unsafe_cleanup" in str(exc) or "拒绝" in str(exc) or "归属" in str(exc), exc
    else:
        raise AssertionError("无归属标记的既有目录被物化清理，哨兵应保持不变")
    assert sentinel.read_text(encoding="utf-8") == "keep-me\n"

    home_like = tmp_path / "home"
    home_like.mkdir()
    home_sentinel = home_like / "sentinel.txt"
    home_sentinel.write_text("keep-home\n", encoding="utf-8")
    try:
        module.materialize("flow-hvac", home_like)
    except Exception as exc:
        assert "unsafe_cleanup" in str(exc) or "拒绝" in str(exc) or "归属" in str(exc), exc
    else:
        raise AssertionError("用户目录被物化清理，哨兵应保持不变")
    assert home_sentinel.read_text(encoding="utf-8") == "keep-home\n"


@NEEDS_BUILD
def test_hvac_dual_mode_build_and_consistency(tmp_path) -> None:
    module = _load_script()
    summary = module.run_slice("flow-hvac", "a", tmp_path / "a", build=True)
    doc = summary["document"]
    vis = summary["visual"]
    assert 12 <= doc["pages"] <= 20, doc
    assert 10 <= vis["pages"] <= 14, vis
    assert summary["synthetic"] is True and summary["draft"] is True
    assert summary["formal_export"].startswith("not_run")
    keys = summary["key_numbers"]
    assert keys["finish_date"] == "2026-12-31"
    assert keys["labor_peak"] == 13.0
    project = Path(summary["project"])
    for rel in (
        "analysis/work-packages.json",
        "plans/flow.json",
        "plans/handover.json",
        "plans/labor.json",
    ):
        assert (project / rel).is_file(), rel
    chapters = sorted((project / "chapters").glob("*.typ"))
    assert len(chapters) == len(json.loads((project / "data" / "document_config.json").read_text(encoding="utf-8"))["chapters"])
    chapter = "\n".join(p.read_text(encoding="utf-8") for p in chapters)
    assert "table.header" in chapter and "repeat: true" in chapter
    assert "图" in chapter or "表" in chapter
    pages = sorted((project / "pages").glob("*.typ"))
    assert 10 <= len(pages) <= 14


@NEEDS_BUILD
def test_variant_changes_numbers_and_pages(tmp_path) -> None:
    module = _load_script()
    base = module.run_slice("flow-hvac", "a", tmp_path / "a", build=True)
    variant = module.run_slice("flow-hvac", "b", tmp_path / "b", build=True)
    assert variant["key_numbers"]["finish_date"] != base["key_numbers"]["finish_date"]
    assert variant["key_numbers"]["labor_peak"] != base["key_numbers"]["labor_peak"]
    assert variant["document"]["pages"] >= base["document"]["pages"]
    var_text = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((Path(variant["project"]) / "chapters").glob("*.typ"))
    )
    assert "2027-01-05" in var_text
    # 基础完成日仍可作为个别活动/历史日期出现，不能据此判旧值残留；以 finish_date 与
    # 摘要页的完成日字段为准。


@NEEDS_BUILD
def test_building_renovation_dual_mode_and_variant(tmp_path) -> None:
    module = _load_script()
    base = module.run_slice("flow-building-renovation", "a", tmp_path / "a", build=True)
    assert 12 <= base["document"]["pages"] <= 20, base["document"]
    assert 10 <= base["visual"]["pages"] <= 14, base["visual"]
    assert base["key_numbers"]["finish_date"] == "2026-12-30"
    assert base["key_numbers"]["labor_peak"] == 7.0
    variant = module.run_slice("flow-building-renovation", "b", tmp_path / "b", build=True)
    assert variant["key_numbers"]["finish_date"] == "2026-12-31"
    assert variant["key_numbers"]["labor_peak"] == 8.0
    assert variant["key_numbers"]["finish_date"] != base["key_numbers"]["finish_date"]
    var_text = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted((Path(variant["project"]) / "chapters").glob("*.typ"))
    )
    assert "2026-12-31" in var_text


@NEEDS_BUILD
def test_full_draft_pipeline(tmp_path) -> None:
    module = _load_script()
    summary = module.run_slice(
        "flow-building-renovation", "a", tmp_path / "p", build=True, pipeline=True
    )
    pipeline = summary["pipeline"]
    assert [s["exit"] for s in pipeline["steps"]] == [0, 0, 0, 0]
    assert pipeline["draft"] is True
    files = pipeline["files"]
    assert {f["kind"] for f in files} == {"document", "visual"}
    assert next(f for f in files if f["kind"] == "document")["pages"] == 14
    assert next(f for f in files if f["kind"] == "visual")["pages"] == 12
    scoring = pipeline["scoring"]
    assert scoring["criteria_count"] == 4 and scoring["total_max"] == 100.0
    assert scoring["certain_score"] == 0.0
    assert scoring["conservative_low"] == 0.0
    assert scoring["optimistic_high"] == 100.0
    assert pipeline["review"]["blockers"] is True
    assert pipeline["machine_prescreen"]["scope"] == "machine_prescreen_only"
    assert pipeline["machine_prescreen"]["status"] == "ok"
    assert Path(pipeline["draft_manifest"]).is_file()
    project = Path(summary["project"])
    blocks = json.loads((project / "data" / "content_blocks.json").read_text(encoding="utf-8"))
    assert len(blocks) == 8
    assert all(b["criterion_ids"] for b in blocks)
    block_pages = json.loads(
        (project / "build" / "document" / "block-page-index.json").read_text(encoding="utf-8")
    )
    assert {b["block_id"] for b in blocks} == {b["block_id"] for b in block_pages}
    assert all(isinstance(b["page"], int) and b["page"] >= 1 for b in block_pages)
    matrix = json.loads((project / "analysis" / "response-matrix.json").read_text(encoding="utf-8"))
    # 合成草稿没有真实证据/评分：矩阵必须显式报告 4 项无证据，不得假装已覆盖。
    assert matrix["summary"]["criteria_without_evidence"] == 4
    assert matrix["summary"]["criteria_covered"] == 0
