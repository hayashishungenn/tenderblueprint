"""评分表列角色映射测试（T20）：合成候选行，不依赖 PDF。

覆盖列角色别名匹配、Decimal 分值解析、缺列 incomplete、
同角色多列 ambiguous、总分列单独标记、坏候选报错与确定性，
以及 map_scoring_rows 的报告写入/旧文件清理。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.requirements.scoring_table import (
    ScoringTableError,
    map_scoring_rows,
    map_scoring_table,
)
from tenderblueprint.workflow.state import init_project

HEADER = ["序号", "评分项", "分值", "评分标准"]


def make_candidate(
    texts: list[str],
    *,
    header_text: list[str] | None = None,
    row_index: int = 1,
    logical_table_id: str = "ltbl-test",
) -> dict:
    cells = [
        {"row": row_index, "col": i, "text": t, "row_span": 1, "col_span": 1,
         "bbox": {"x0": float(i * 10), "top": 0.0, "x1": float(i * 10 + 10), "bottom": 10.0}}
        for i, t in enumerate(texts)
    ]
    return {
        "candidate_id": f"cand-{row_index}",
        "source_id": "src-1",
        "page": 1,
        "table_id": "tbl-test",
        "logical_table_id": logical_table_id,
        "row_index": row_index,
        "data_index": row_index - 1,
        "texts": list(texts),
        "cells": cells,
        "header_text": list(HEADER if header_text is None else header_text),
        "header_rows": [0],
        "locator": {"page": 1, "bbox": {"x0": 0.0, "top": 10.0, "x1": 50.0, "bottom": 20.0}},
        "confidence": "structure_only",
    }


def make_doc(candidates: list[dict], **extra) -> dict:
    return {"candidates": candidates, **extra}


def test_basic_role_mapping_and_decimal_scores() -> None:
    doc = make_doc([
        make_candidate(["1", "施工组织设计", "20", "优良完整得满分"], row_index=1),
        make_candidate(["2", "进度计划", "15.5", "计划合理得满分"], row_index=2),
        make_candidate(["3", "质量保证", "待定", "按缺陷扣分"], row_index=3),
    ])

    report = map_scoring_table(doc)

    assert report["status"] == "ok"
    assert report["summary"]["rows"] == 3
    assert report["summary"]["mapped"] == 3
    assert report["summary"]["score_parsed"] == 2
    assert report["summary"]["ambiguous"] == 0
    assert report["summary"]["incomplete"] == 0
    assert report["not_implemented"] == [
        "semantic_rule_validation",
        "criterion_creation",
        "total_score_reconciliation",
    ]

    table = report["tables"][0]
    assert table["column_roles"] == {
        "item_code": 0, "criterion": 1, "score": 2, "rule": 3,
    }
    assert table["total_columns"] == []

    rows = report["rows"]
    assert rows[0]["criterion_text"] == "施工组织设计"
    assert rows[0]["item_code"] == "1"
    assert rows[0]["score_raw"] == "20"
    assert rows[0]["score_value"] == 20
    assert rows[0]["rule_text"] == "优良完整得满分"
    assert rows[0]["confidence"] == "structure_mapped"
    assert "req-import" in rows[0]["note"]
    assert rows[0]["mapping_status"] == "mapped"
    assert rows[0]["locator"]["page"] == 1
    assert rows[0]["locator"]["bbox"]["x1"] > rows[0]["locator"]["bbox"]["x0"]
    assert [c["text"] for c in rows[0]["cells"]] == ["1", "施工组织设计", "20", "优良完整得满分"]

    assert rows[1]["score_value"] == 15.5

    # 无法纯数字解析 -> null + 警告，不猜分值
    assert rows[2]["score_raw"] == "待定"
    assert rows[2]["score_value"] is None
    assert any(w["code"] == "score_unparsed" for w in rows[2]["warnings"])


def test_aliases_and_multirow_header_text() -> None:
    # 多行拼接表头 + 别名列名
    header = ["编号", "评审因素/子项", "满分", "评审标准"]
    doc = make_doc([
        make_candidate(["A1", "安全文明", "10.50", "达标得满分"], header_text=header),
    ])

    report = map_scoring_table(doc)

    table = report["tables"][0]
    assert table["column_roles"]["item_code"] == 0
    assert table["column_roles"]["criterion"] == 1
    assert table["column_roles"]["score"] == 2
    assert table["column_roles"]["rule"] == 3
    assert report["rows"][0]["score_value"] == 10.5


def test_missing_score_column_incomplete() -> None:
    header = ["序号", "评分项", "评分标准"]
    doc = make_doc([
        make_candidate(["1", "施工组织设计", "优良完整得满分"], header_text=header),
    ])

    report = map_scoring_table(doc)

    assert report["status"] == "partial"
    assert report["summary"]["incomplete"] == 1
    assert report["summary"]["mapped"] == 0
    row = report["rows"][0]
    assert row["mapping_status"] == "incomplete"
    assert "missing_score_column" in row["incomplete_reasons"]
    assert row["score_raw"] is None
    assert row["score_value"] is None
    # 评分项列仍可映射，不因缺分值列而丢失已确定字段
    assert row["criterion_text"] == "施工组织设计"
    assert any(w["code"] == "mapping_incomplete" for w in row["warnings"])


def test_missing_criterion_column_incomplete() -> None:
    header = ["序号", "分值", "评分标准"]
    doc = make_doc([
        make_candidate(["1", "20", "优良完整得满分"], header_text=header),
    ])

    report = map_scoring_table(doc)

    row = report["rows"][0]
    assert row["mapping_status"] == "incomplete"
    assert "missing_criterion_column" in row["incomplete_reasons"]
    assert row["criterion_text"] is None
    assert row["score_value"] == 20


def test_duplicate_role_columns_ambiguous_first_chosen() -> None:
    header = ["评分项", "分值", "分数", "评分标准"]
    doc = make_doc([
        make_candidate(["施工组织设计", "20", "99", "优良完整得满分"], header_text=header, row_index=1),
        make_candidate(["进度计划", "15", "88", "计划合理得满分"], header_text=header, row_index=2),
    ])

    report = map_scoring_table(doc)

    table = report["tables"][0]
    assert table["role_candidates"]["score"] == [1, 2]
    assert table["column_roles"]["score"] == 1
    assert any(w["code"] == "ambiguous_column" for w in table["warnings"])
    # summary.ambiguous 按受影响行计
    assert report["summary"]["ambiguous"] == 2
    assert report["summary"]["ambiguous_tables"] == 1
    assert report["rows"][0]["score_value"] == 20
    assert report["rows"][1]["score_value"] == 15
    for row in report["rows"]:
        warnings = [w for w in row["warnings"] if w["code"] == "ambiguous_column"]
        assert len(warnings) == 1
        assert warnings[0]["role"] == "score"
        assert warnings[0]["columns"] == [1, 2]
        assert warnings[0]["chosen"] == 1


def test_total_column_marked_separately_not_mapped() -> None:
    header = ["序号", "评分项", "分值", "评分标准", "合计"]
    doc = make_doc([
        make_candidate(["1", "施工组织设计", "20", "优良完整得满分", "100"], header_text=header),
    ])

    report = map_scoring_table(doc)

    table = report["tables"][0]
    assert table["total_columns"] == [
        {"column": 4, "header_text": "合计", "matched_alias": "合计"}
    ]
    assert table["column_roles"]["score"] == 2
    assert 4 not in table["role_candidates"]["score"]
    row = report["rows"][0]
    assert row["score_value"] == 20
    assert row["total_values"] == [
        {"column": 4, "header_text": "合计", "value": "100"}
    ]
    assert report["summary"]["total_columns"] == 1


def test_header_fallback_from_logical_tables() -> None:
    candidate = make_candidate(["1", "施工组织设计", "20", "优良完整得满分"])
    del candidate["header_text"]
    doc = {
        "candidates": [candidate],
        "logical_tables": [
            {"logical_table_id": "ltbl-test", "header_text": HEADER}
        ],
    }

    report = map_scoring_table(doc)

    assert report["rows"][0]["criterion_text"] == "施工组织设计"
    assert report["rows"][0]["score_value"] == 20


def test_empty_candidates_zero_rows() -> None:
    report = map_scoring_table({"candidates": []})

    assert report["summary"] == {
        "rows": 0, "mapped": 0, "score_parsed": 0, "ambiguous": 0,
        "incomplete": 0, "tables": 0, "ambiguous_tables": 0, "total_columns": 0,
    }
    assert report["rows"] == []
    assert report["status"] == "ok"


def test_bad_candidates_invalid() -> None:
    with pytest.raises(ScoringTableError) as excinfo:
        map_scoring_table({"nope": []})
    assert excinfo.value.code == "candidates_invalid"

    with pytest.raises(ScoringTableError) as excinfo:
        map_scoring_table({"candidates": ["not-an-object"]})
    assert excinfo.value.code == "candidates_invalid"

    with pytest.raises(ScoringTableError) as excinfo:
        map_scoring_table({"candidates": [{"source_id": "src-1"}]})
    assert excinfo.value.code == "candidates_invalid"

    with pytest.raises(ScoringTableError) as excinfo:
        map_scoring_table(Path("does-not-exist-scoring-candidates.json"))
    assert excinfo.value.code == "candidates_missing"


def test_score_parsing_strictness() -> None:
    doc = make_doc([
        make_candidate(["1", "甲项", "20分", "规则"], row_index=1),
        make_candidate(["2", "乙项", "0", "规则"], row_index=2),
        make_candidate(["3", "丙项", "", "规则"], row_index=3),
    ])

    report = map_scoring_table(doc)

    rows = report["rows"]
    # 带单位文本不按纯数字解析，不猜分值
    assert rows[0]["score_value"] is None
    assert any(w["code"] == "score_unparsed" for w in rows[0]["warnings"])
    assert rows[1]["score_value"] == 0
    # 空单元格：null 但不产生 score_unparsed 警告（无可解析内容）
    assert rows[2]["score_value"] is None
    assert not any(w["code"] == "score_unparsed" for w in rows[2]["warnings"])


def test_determinism_except_generated_at() -> None:
    doc = make_doc([
        make_candidate(["1", "施工组织设计", "20", "优良完整得满分"], row_index=1),
        make_candidate(["2", "进度计划", "15.5", "计划合理得满分"], row_index=2),
    ])

    first = map_scoring_table(copy_doc(doc))
    second = map_scoring_table(copy_doc(doc))

    first.pop("generated_at")
    second.pop("generated_at")
    assert first == second


def copy_doc(doc: dict) -> dict:
    return json.loads(json.dumps(doc))


def _write_project_candidates(project: Path, doc: dict) -> Path:
    path = project / "analysis" / "tables" / "scoring-candidates.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def test_map_scoring_rows_writes_report_and_cleans_stale(tmp_path) -> None:
    project = tmp_path
    init_project(project, name="评分表映射测试")
    doc = make_doc([
        make_candidate(["1", "施工组织设计", "20", "优良完整得满分"], row_index=1),
    ])
    _write_project_candidates(project, doc)

    stale = project / "analysis" / "scoring-table-rows.json"
    stale.write_text('{"stale": true}', encoding="utf-8")

    report = map_scoring_rows(project)

    assert report["source"] == "analysis/tables/scoring-candidates.json"
    written = json.loads(stale.read_text(encoding="utf-8"))
    assert "stale" not in written
    assert written["summary"] == report["summary"]
    assert written["rows"][0]["criterion_text"] == "施工组织设计"
    assert written["rows"][0]["score_value"] == 20

    second = map_scoring_rows(project)
    second.pop("generated_at")
    report.pop("generated_at")
    assert second == report


def test_map_scoring_rows_missing_candidates(tmp_path) -> None:
    project = tmp_path
    init_project(project, name="评分表映射缺失测试")

    with pytest.raises(ScoringTableError) as excinfo:
        map_scoring_rows(project)

    assert excinfo.value.code == "candidates_missing"


def test_map_scoring_rows_bad_json_cleans_old_report(tmp_path) -> None:
    project = tmp_path
    init_project(project, name="评分表映射坏文件测试")
    candidates = project / "analysis" / "tables" / "scoring-candidates.json"
    candidates.parent.mkdir(parents=True, exist_ok=True)
    candidates.write_text("{bad json", encoding="utf-8")
    stale = project / "analysis" / "scoring-table-rows.json"
    stale.write_text('{"stale": true}', encoding="utf-8")

    with pytest.raises(ScoringTableError) as excinfo:
        map_scoring_rows(project)

    assert excinfo.value.code == "candidates_invalid"
    # 失败时旧报告已清理，不保留陈旧结果冒充本次结果
    assert not stale.exists()
