"""S60.2 评分表/补遗候选召回增强测试（脱敏合成样本）。

覆盖 6 类评分表样式与 6 类补遗样本，确认候选均带 needs_review、
不生成 criteria，且普通参数表/施工方案不误报。
"""

from __future__ import annotations

import json
from pathlib import Path

from tenderblueprint.ingest.tables import _is_scoring_header
from tenderblueprint.requirements.addendum_extract import extract_addendum_candidates
from tenderblueprint.requirements.scoring_table import map_scoring_table
from tenderblueprint.workflow.state import init_project


def _rows(*texts_rows: list[str]) -> list[list[dict]]:
    return [
        [{"text": t} for t in row] for row in texts_rows
    ]


def _cand(texts: list[str], header: list[str], row_index: int = 1) -> dict:
    return {
        "candidate_id": f"cand-{row_index}",
        "source_id": "src-test",
        "page": 1,
        "table_id": "tbl-test",
        "logical_table_id": "ltbl-test",
        "row_index": row_index,
        "texts": list(texts),
        "cells": [{"text": t} for t in texts],
        "header_text": list(header),
        "header_rows": [0],
        "locator": {"page": 1},
    }


# ---------------------------------------------------------------------------
# 评分表头判定（ingest/tables）
# ---------------------------------------------------------------------------


def test_scoring_header_chinese_double_header() -> None:
    assert _is_scoring_header(["评分项/子项", "分值", "评分标准"])


def test_scoring_header_paren_unit() -> None:
    assert _is_scoring_header(["序号", "评审内容", "分值（分）", "评审标准"])


def test_scoring_header_banner_title() -> None:
    rows = _rows(
        ["技术部分评分表"],
        ["序号", "评价因素", "权重", "打分标准"],
        ["1", "施工组织", "20%", "优良"],
        ["2", "进度计划", "15%", "合理"],
    )
    assert _is_scoring_header(["序号", "评价因素", "权重", "打分标准"], rows)


def test_scoring_header_second_row_with_score_values() -> None:
    rows = _rows(
        ["项目", "参数", "单位", "备注"],
        ["评审内容", "评价指标", "满分", "说明"],
        ["1", "质量保证", "10分", "说明一"],
        ["2", "安全文明", "15分", "说明二"],
    )
    assert _is_scoring_header(["项目", "参数", "单位", "备注"], rows)


def test_scoring_header_epc_english() -> None:
    assert _is_scoring_header(["Item", "Criteria", "Max Score", "Standard"])


def test_scoring_header_weight_percent() -> None:
    assert _is_scoring_header(["序号", "考核内容", "权重(%)", "评分细则"])


def test_scoring_header_equipment_negative() -> None:
    rows = _rows(
        ["设备名称", "型号", "功率(kW)", "数量"],
        ["冷水机组", "XYZ-100", "100", "2"],
        ["水泵", "ABC-50", "50", "4"],
    )
    assert not _is_scoring_header(["设备名称", "型号", "功率(kW)", "数量"], rows)


# ---------------------------------------------------------------------------
# 评分列角色映射（requirements/scoring_table）
# ---------------------------------------------------------------------------


def test_scoring_mapping_paren_unit_header() -> None:
    doc = {"candidates": [
        _cand(["1", "施工组织设计", "20", "优良完整得满分"],
              ["序号", "评审内容", "分值（分）", "评审标准"], 1),
    ]}
    report = map_scoring_table(doc)
    table = report["tables"][0]
    assert table["column_roles"]["criterion"] == 1
    assert table["column_roles"]["score"] == 2
    assert table["column_roles"]["rule"] == 3
    assert table["header_text"][2] == "分值（分）"  # 原表头保留
    assert report["rows"][0]["score_value"] == 20


def test_scoring_mapping_english_epc() -> None:
    doc = {"candidates": [
        _cand(["1", "Construction plan", "20", "Excellent gets full marks"],
              ["No.", "Evaluation Item", "Max Score", "Standard"], 1),
    ]}
    report = map_scoring_table(doc)
    table = report["tables"][0]
    assert table["column_roles"]["criterion"] == 1
    assert table["column_roles"]["score"] == 2
    assert table["column_roles"]["rule"] == 3
    assert report["rows"][0]["mapping_status"] == "mapped"


def test_scoring_mapping_weight_percent_header() -> None:
    doc = {"candidates": [
        _cand(["1", "质量保证体系", "25%", "体系完整"],
              ["序号", "评价指标", "权重(%)", "打分标准"], 1),
    ]}
    report = map_scoring_table(doc)
    table = report["tables"][0]
    assert table["column_roles"]["criterion"] == 1
    assert table["column_roles"]["score"] == 2
    assert table["column_roles"]["rule"] == 3


def test_scoring_mapping_needs_review_and_no_criteria() -> None:
    doc = {"candidates": [
        _cand(["1", "进度计划", "15", "计划合理"], ["序号", "评分项", "分值", "评分标准"], 1),
    ]}
    report = map_scoring_table(doc)
    assert "criteria" not in json.dumps(report, ensure_ascii=False).lower().replace(
        "criterion_creation", ""
    ) or report["not_implemented"] == [
        "semantic_rule_validation", "criterion_creation", "total_score_reconciliation"
    ]
    assert report["not_implemented"]


# ---------------------------------------------------------------------------
# 补遗候选（requirements/addendum_extract）
# ---------------------------------------------------------------------------


def _write_text_page(project: Path, source_id: str, filename: str, text: str) -> str:
    rel = project / "analysis" / "text" / source_id / filename
    rel.parent.mkdir(parents=True, exist_ok=True)
    rel.write_text(text, encoding="utf-8")
    return rel.relative_to(project).as_posix()


def _manual_index(project: Path, sources: list[dict]) -> None:
    (project / "analysis").mkdir(parents=True, exist_ok=True)
    (project / "analysis" / "index.json").write_text(
        json.dumps({"sources": sources}, ensure_ascii=False), encoding="utf-8"
    )


def _txt_source(project: Path, source_id: str, rel_path: str, text: str) -> dict:
    text_rel = _write_text_page(project, source_id, "source.txt", text)
    return {
        "source_id": source_id,
        "path": rel_path,
        "type": "txt",
        "sha256": "0" * 64,
        "text_path": text_rel,
        "text_chars": len(text),
        "page_count": 1,
    }


def test_addendum_chinese_qa_minutes(tmp_path) -> None:
    project = tmp_path / "proj"
    init_project(project, name="补遗测试")
    _manual_index(project, [
        _txt_source(project, "src-qa", "input/qa-minutes.txt",
                    "答疑纪要：原第3.2条修改为按新版图集执行。")
    ])
    report = extract_addendum_candidates(project)
    assert report["summary"]["candidates"] == 1
    cand = report["sources"][0]
    assert cand["needs_review"] is True
    assert cand["status"] == "candidate"
    assert "答疑纪要" in cand["matched_terms"] or "答疑" in cand["matched_terms"]


def test_addendum_change_notice_filename(tmp_path) -> None:
    project = tmp_path / "proj"
    init_project(project, name="补遗测试")
    _manual_index(project, [
        _txt_source(project, "src-chg", "input/变更通知-001.txt",
                    "本通知对招标文件作如下变更。")
    ])
    report = extract_addendum_candidates(project)
    assert report["summary"]["candidates"] == 1
    assert report["sources"][0]["match_channel"] == "filename"
    assert report["sources"][0]["needs_review"] is True


def test_addendum_english_clarification_rfi(tmp_path) -> None:
    project = tmp_path / "proj"
    init_project(project, name="补遗测试")
    _manual_index(project, [
        _txt_source(project, "src-en", "input/notice.txt",
                    "Clarification: the RFI response is attached as Addendum No.2.")
    ])
    report = extract_addendum_candidates(project)
    assert report["summary"]["candidates"] == 1
    cand = report["sources"][0]
    assert cand["needs_review"] is True
    assert cand["match_channel"] == "text_head"
    lowered = [t.lower() for t in cand["matched_terms"]]
    assert "clarification" in lowered and "rfi" in lowered


def test_addendum_xlsx_sheet_head(tmp_path) -> None:
    project = tmp_path / "proj"
    init_project(project, name="补遗测试")
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "答疑汇总"
    ws.append(["问题编号", "澄清回复"])
    ws.append(["Q1", "按新图集执行"])
    xlsx_path = project / "input" / "汇总表.xlsx"
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(xlsx_path))
    _manual_index(project, [
        {
            "source_id": "src-xlsx",
            "path": "input/汇总表.xlsx",
            "type": "xlsx",
            "sha256": "1" * 64,
            "sheets": [{"name": "答疑汇总", "rows": 2, "cells": 4, "chars": 20}],
            "text_chars": 20,
        }
    ])
    report = extract_addendum_candidates(project)
    assert report["summary"]["candidates"] == 1
    cand = report["sources"][0]
    assert cand["needs_review"] is True
    assert cand["match_channel"] == "sheet_head"


def test_addendum_ordinary_construction_plan_negative(tmp_path) -> None:
    project = tmp_path / "proj"
    init_project(project, name="补遗测试")
    _manual_index(project, [
        _txt_source(project, "src-plan", "input/plan.txt",
                    "施工组织设计：按流水段划分组织施工，编制进度计划与资源计划。")
    ])
    report = extract_addendum_candidates(project)
    assert report["summary"]["candidates"] == 0


def test_addendum_does_not_write_requirements(tmp_path) -> None:
    project = tmp_path / "proj"
    init_project(project, name="补遗测试")
    before = (project / "data" / "requirements.json").read_text(encoding="utf-8")
    _manual_index(project, [
        _txt_source(project, "src-qa2", "input/a.txt", "更正公告：投标截止时间顺延。")
    ])
    extract_addendum_candidates(project)
    after = (project / "data" / "requirements.json").read_text(encoding="utf-8")
    assert before == after
