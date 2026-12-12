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
    # R06：每块同时保留全部页码列表（pages/pdf_pages）且 page 为最小页。
    assert all(
        b.get("pages") == b.get("pdf_pages")
        and b["pages"]
        and b["page"] == min(b["pages"])
        and b["pages"] == sorted(set(b["pages"]))
        for b in block_pages
    )
    matrix = json.loads((project / "analysis" / "response-matrix.json").read_text(encoding="utf-8"))
    for row in matrix["rows"]:
        if row["kind"] != "criterion":
            continue
        linked = [b["block_id"] for b in blocks if row["id"] in (b.get("criterion_ids") or [])]
        page_by_block = {b["block_id"]: b.get("pages") or [b["page"]] for b in block_pages}
        expected_pages = sorted({p for bid in linked for p in page_by_block.get(bid, [])})
        assert row["pdf_pages"] == expected_pages, row
        assert row["pdf_page"] == (expected_pages[0] if expected_pages else None), row
        assert row["page_source"] == ("blocks" if expected_pages else "unavailable"), row
    # 合成草稿没有真实证据/评分：矩阵必须显式报告 4 项无证据，不得假装已覆盖。
    assert matrix["summary"]["criteria_without_evidence"] == 4
    assert matrix["summary"]["criteria_covered"] == 0


def _synthetic_disordered_brief() -> dict:
    return {
        "chapters": [
            {"id": "ch1", "title": "一", "scoring_ids": []},
            {"id": "ch2", "title": "二", "scoring_ids": []},
            {"id": "ch3", "title": "三", "scoring_ids": []},
            {"id": "ch4", "title": "四", "scoring_ids": []},
            {"id": "ch5", "title": "五", "scoring_ids": []},
        ],
        "scoring_items": [
            # 乱序：第一项不应得到 ch1（旧按枚举序号猜章节）。
            {"id": "SC-02", "name": "进度", "weight": 40, "responds_in": "文字型第5章", "evidence": "x"},
            {"id": "SC-01", "name": "组织", "weight": 40, "responds_in": "文字型第2章、第3章", "evidence": "y"},
            {"id": "SC-99", "name": "无映射", "weight": 20, "responds_in": "", "evidence": "z"},
        ],
    }


def test_scoring_inputs_chapter_from_mapping_not_enumeration(tmp_path) -> None:
    module = _load_script()
    from tenderblueprint.workflow.state import init_project

    project = tmp_path / "proj"
    init_project(project, name="评分映射测试")
    (project / "data" / "content_blocks.json").write_text(
        json.dumps(
            [
                {"block_id": "blk-sched", "chapter": "ch5", "criterion_ids": ["SC-02"], "status": "draft"},
                {"block_id": "blk-org-1", "chapter": "ch2", "criterion_ids": ["SC-01"], "status": "draft"},
                {"block_id": "blk-org-2", "chapter": "ch3", "criterion_ids": ["SC-01"], "status": "draft"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    module.write_scoring_inputs(project, _synthetic_disordered_brief())
    criteria = json.loads((project / "data" / "criteria.json").read_text(encoding="utf-8"))
    by_id = {c["criterion_id"]: c for c in criteria}
    assert [c["criterion_id"] for c in criteria] == ["SC-02", "SC-01", "SC-99"]
    assert by_id["SC-02"]["chapter_id"] == "ch5"
    assert by_id["SC-02"]["chapter_ids"] == ["ch5"]
    assert by_id["SC-02"]["location_status"] == "located"
    assert by_id["SC-01"]["chapter_id"] == "ch2"
    assert by_id["SC-01"]["chapter_ids"] == ["ch2", "ch3"]
    assert by_id["SC-99"]["chapter_id"] == ""
    assert by_id["SC-99"]["chapter_ids"] == []
    assert by_id["SC-99"]["location_status"] == "unlocated"


def test_scoring_inputs_matrix_multi_page_complete(tmp_path) -> None:
    module = _load_script()
    from tenderblueprint.requirements.matrix import build_response_matrix
    from tenderblueprint.workflow.state import init_project

    project = tmp_path / "proj2"
    init_project(project, name="矩阵多页测试")
    (project / "data" / "content_blocks.json").write_text(
        json.dumps(
            [
                {"block_id": "blk-sched", "chapter": "ch5", "criterion_ids": ["SC-02"], "status": "draft"},
                {"block_id": "blk-org-1", "chapter": "ch2", "criterion_ids": ["SC-01"], "status": "draft"},
                {"block_id": "blk-org-2", "chapter": "ch3", "criterion_ids": ["SC-01"], "status": "draft"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    module.write_scoring_inputs(project, _synthetic_disordered_brief())
    (project / "build" / "document").mkdir(parents=True, exist_ok=True)
    (project / "build" / "document" / "block-page-index.json").write_text(
        json.dumps(
            [
                {"block_id": "blk-org-2", "page": 9, "pages": [9]},
                {"block_id": "blk-org-1", "page": 3, "pages": [3]},
                {"block_id": "blk-sched", "page": 12, "pages": [12]},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    report = build_response_matrix(project)
    rows = {r["id"]: r for r in report["rows"] if r["kind"] == "criterion"}
    assert rows["SC-01"]["pdf_pages"] == [3, 9]
    assert rows["SC-01"]["pdf_page"] == 3
    assert rows["SC-01"]["page_source"] == "blocks"
    assert rows["SC-02"]["pdf_pages"] == [12]
    assert rows["SC-99"]["pdf_pages"] == []
    assert rows["SC-99"]["pdf_page"] is None
    assert rows["SC-99"]["page_source"] == "unavailable"
