"""响应矩阵与覆盖诊断测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.ingest.indexer import index_inputs
from tenderblueprint.requirements.matrix import MatrixError, build_response_matrix
from tenderblueprint.workflow.state import init_project, load_state


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_analysis_project(tmp_path: Path, unaddressed: bool = True, open_conflict: bool = False) -> Path:
    init_project(tmp_path, name="响应矩阵测试")
    # S22a 证据来源绑定：ev-1 引用的 src-1 须在 sources.json 登记为可用来源，
    # 基线夹具才构成完整输入（断言不变，仅补齐登记）。
    write_json(
        tmp_path / "data" / "sources.json",
        [
            {
                "source_id": "src-1",
                "path": "input/tender.txt",
                "type": "txt",
                "sha256": hashlib.sha256(b"s22a-analysis-fixture").hexdigest(),
                "status": "registered",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "evidence.json",
        [
            {
                "evidence_id": "ev-1",
                "source_id": "src-1",
                "locator": {"page": 1},
                "review_status": "verified",
            }
        ],
    )
    requirements = [
        {
            "req_id": "req-1",
            "text": "提供施工组织设计",
            "category": "MAND",
            "mandatory": True,
            "applicability": "applicable",
            "status": "verified",
            "evidence_ids": ["ev-1"],
            "target_section": "第1章",
        }
    ]
    if unaddressed:
        requirements.append(
            {
                "req_id": "req-2",
                "text": "提供深基坑专项方案",
                "category": "MAND",
                "mandatory": True,
                "applicability": "applicable",
                "status": "open",
                "evidence_ids": [],
                "target_section": "第5章",
            }
        )
    write_json(tmp_path / "data" / "requirements.json", requirements)
    write_json(
        tmp_path / "data" / "criteria.json",
        [
            {
                "criterion_id": "crit-1",
                "rule_text": "施工组织设计完整性",
                "max_score": 10,
                "kind": "subjective",
                "status": "scored",
                "evidence_ids": ["ev-1"],
            }
        ],
    )
    write_json(
        tmp_path / "data" / "content_blocks.json",
        [
            {
                "block_id": "block-1",
                "chapter": "第1章",
                "requirement_ids": ["req-1"],
                "criterion_ids": ["crit-1"],
                "status": "reviewed",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "conflicts.json",
        [
            {
                "conflict_id": "conf-1",
                "topic": "评分分值不一致",
                "kind": "scoring_rule",
                "status": "open" if open_conflict else "resolved",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "open_questions.json",
        [
            {
                "question_id": "q-1",
                "topic": "工期",
                "question": "以哪份文件为准？",
                "blocking": False,
                "status": "open",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "missing_data.json",
        [{"missing_id": "miss-1", "description": "地勘报告", "status": "requested"}],
    )
    return tmp_path


def test_reindex_invalidates_legacy_evidence_even_if_review_flag_reset(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    src = project / "input" / "tender.txt"
    src.write_text("提供施工组织设计", encoding="utf-8")
    first = index_inputs(project)["sources"][0]
    path = project / "data" / "evidence.json"
    record = {"evidence_id": "ev-1", "source_id": first["source_id"], "locator": {"page": 1},
              "excerpt": "提供施工组织设计", "review_status": "verified"}
    write_json(path, [record])
    index_inputs(project)
    assert build_response_matrix(project)["summary"]["mandatory_coverage"] == 1
    src.write_text("仅提供设备清单", encoding="utf-8")
    second = index_inputs(project)["sources"][0]
    assert first["sha256"] != second["sha256"]
    evidence = json.loads(path.read_text(encoding="utf-8"))
    assert evidence[0]["review_status"] == "needs_check"
    assert evidence[0]["source_sha256"] == first["sha256"]
    evidence[0]["review_status"] = "verified"
    write_json(path, evidence)
    report = build_response_matrix(project)
    assert report["summary"]["mandatory_coverage"] == 0
    assert report["evidence_needs_check"] == ["ev-1"]


def test_matrix_reports_unaddressed_mandatory(tmp_path) -> None:
    project = make_analysis_project(tmp_path)
    report = build_response_matrix(project)
    summary = report["summary"]
    assert summary["requirements"] == 2
    assert summary["mandatory_total"] == 2
    assert summary["mandatory_covered"] == 1
    assert summary["mandatory_coverage"] == 0.5
    assert summary["unaddressed_mandatory"] == 1
    assert summary["criteria_coverage"] == 1.0
    assert summary["missing_items"] == 1
    assert summary["blockers"] is True
    assert report["unaddressed_mandatory"][0]["req_id"] == "req-2"

    assert (project / "analysis" / "response-matrix.json").is_file()
    assert (project / "analysis" / "coverage.json").is_file()
    csv_text = (project / "analysis" / "response-matrix.csv").read_text(encoding="utf-8-sig")
    assert "req-1" in csv_text and "req-2" in csv_text
    state = load_state(project)
    assert state["stages"]["analysis"]["status"] == "needs_review"
    assert state["stages"]["analysis"]["artifacts"]


def test_open_conflict_blocks(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False, open_conflict=True)
    report = build_response_matrix(project)
    assert report["summary"]["open_conflicts"] == 1
    assert report["summary"]["blockers"] is True
    assert report["open_conflicts"] == ["conf-1"]


def test_no_blockers_stage_in_progress(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    report = build_response_matrix(project)
    assert report["summary"]["blockers"] is False
    assert load_state(project)["stages"]["analysis"]["status"] == "in_progress"


def test_analyze_cli_strict(tmp_path, capsys) -> None:
    project = make_analysis_project(tmp_path)
    code = main(["analyze", "--project", str(project), "--json"])
    assert code == 0
    capsys.readouterr()
    code = main(["analyze", "--project", str(project), "--strict"])
    assert code == 1


def test_boq_diagnostics(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    write_json(
        project / "data" / "boq_items.json",
        [
            {"item_id": "boq-1", "code": "0301", "description": "管道", "quantity": None, "unit": "m"},
            {"item_id": "boq-2", "code": "0301", "description": "阀门", "quantity": 3, "unit": "个"},
            {"item_id": "boq-3", "code": "0302", "description": "支架", "quantity": -1, "unit": "kg"},
            {"item_id": "boq-4", "code": "0303", "description": "特殊项", "quantity": 1, "unit": "怪单位"},
        ],
    )
    report = build_response_matrix(project)
    summary = report["summary"]
    assert summary["boq_items"] == 4
    assert summary["boq_quantity_missing"] == 1
    assert summary["boq_quantity_invalid"] == 1
    assert summary["duplicate_boq_codes"] == 1
    assert report["boq_quantity_missing"] == ["boq-1"]
    assert report["duplicate_boq_codes"] == ["0301"]
    assert summary["boq_unknown_units"] == 1
    assert report["boq_unknown_units"] == ["怪单位"]


def test_corrupt_registry_raises(tmp_path) -> None:
    project = make_analysis_project(tmp_path)
    (project / "data" / "requirements.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(MatrixError) as exc:
        build_response_matrix(project)
    assert exc.value.code == "invalid_json"


def test_empty_requirements_is_blocker(tmp_path) -> None:
    project = make_analysis_project(tmp_path)
    write_json(project / "data" / "requirements.json", [])
    report = build_response_matrix(project)
    codes = {i["code"] for i in report["issues"]}
    assert "requirements_empty" in codes
    assert report["summary"]["blockers"] is True


def test_unknown_applicability_blocks(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    path = project / "data" / "requirements.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["applicability"] = "unknown"
    write_json(path, data)
    report = build_response_matrix(project)
    assert report["unknown_applicability"] == ["req-1"]
    assert report["summary"]["blockers"] is True


def test_disq_waiver_requires_basis(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    path = project / "data" / "requirements.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.append(
        {
            "req_id": "req-disq",
            "text": "未按格式密封",
            "category": "DISQ",
            "mandatory": True,
            "applicability": "applicable",
            "status": "waived",
            "evidence_ids": ["ev-1"],
        }
    )
    write_json(path, data)
    report = build_response_matrix(project)
    assert report["unauthorized_waivers"] == ["req-disq"]
    assert any(item["req_id"] == "req-disq" for item in report["open_disq"])
    assert report["summary"]["blockers"] is True


def test_criterion_without_evidence_not_scoreable(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    path = project / "data" / "criteria.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["evidence_ids"] = []
    write_json(path, data)
    report = build_response_matrix(project)
    assert report["criteria_without_evidence"] == ["crit-1"]
    assert report["summary"]["criteria_coverage"] == 0.0
    criterion_row = next(r for r in report["rows"] if r["kind"] == "criterion")
    assert criterion_row["scoreable"] is False


def test_pdf_page_mapping(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    req_path = project / "data" / "requirements.json"
    reqs = json.loads(req_path.read_text(encoding="utf-8"))
    reqs[0]["target_section"] = "ch1"
    write_json(req_path, reqs)
    crit_path = project / "data" / "criteria.json"
    crits = json.loads(crit_path.read_text(encoding="utf-8"))
    crits[0]["chapter_id"] = "ch1"
    write_json(crit_path, crits)
    write_json(
        project / "build" / "document" / "page-index.json",
        [{"chapter_id": "ch1", "title": "工程概况", "start_page": 3}],
    )
    report = build_response_matrix(project)
    # R06：只有章节起始页索引（page-index）时不得猜响应页；无块页索引即 unavailable。
    assert report["summary"]["page_index_available"] is False
    req_row = next(r for r in report["rows"] if r["kind"] == "requirement")
    crit_row = next(r for r in report["rows"] if r["kind"] == "criterion")
    assert req_row["pdf_page"] is None
    assert req_row["pdf_pages"] == []
    assert req_row["page_source"] == "unavailable"
    assert crit_row["pdf_page"] is None
    assert crit_row["pdf_pages"] == []
    assert crit_row["page_source"] == "unavailable"
    assert crit_row["page_mapping"] == "unavailable"


def _set_evidence_review_status(project: Path, status: str | None) -> None:
    path = project / "data" / "evidence.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if status is None:
        data[0].pop("review_status", None)
    else:
        data[0]["review_status"] = status
    write_json(path, data)


def test_rejected_unique_evidence_does_not_cover(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    _set_evidence_review_status(project, "rejected")
    report = build_response_matrix(project)
    summary = report["summary"]
    assert summary["mandatory_covered"] == 0
    assert summary["criteria_covered"] == 0
    assert summary["blockers"] is True
    assert summary["evidence_rejected"] == 1
    assert report["evidence_rejected"] == ["ev-1"]


@pytest.mark.parametrize(
    ("review_status", "covered"),
    [
        ("verified", True),
        ("unreviewed", False),
        ("needs_check", False),
        (None, False),
    ],
)
def test_evidence_review_status_gates_coverage(tmp_path, review_status, covered) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    _set_evidence_review_status(project, review_status)
    report = build_response_matrix(project)
    summary = report["summary"]
    expected = 1 if covered else 0
    assert summary["mandatory_covered"] == expected
    assert summary["criteria_covered"] == expected
    assert summary["evidence_verified"] == expected
    assert summary["evidence_unreviewed"] == (1 if review_status == "unreviewed" else 0)
    assert summary["evidence_needs_check"] == (1 if review_status == "needs_check" else 0)
    assert summary["evidence_missing_status"] == (1 if review_status is None else 0)
    assert summary["evidence_rejected"] == 0
    if review_status == "unreviewed":
        assert summary["evidence_unreviewed"] == 1
        assert report["evidence_unreviewed"] == ["ev-1"]
    if review_status == "needs_check":
        assert report["evidence_needs_check"] == ["ev-1"]
    if review_status is None:
        assert report["evidence_missing_status"] == ["ev-1"]
    if covered:
        assert summary["blockers"] is False
    else:
        assert summary["blockers"] is True
    req_row = next(r for r in report["rows"] if r["kind"] == "requirement")
    crit_row = next(r for r in report["rows"] if r["kind"] == "criterion")
    assert req_row["evidence_complete"] is covered
    assert req_row["covered"] is covered
    assert crit_row["evidence_complete"] is covered
    assert crit_row["scoreable"] is covered
    assert summary["criteria_without_evidence"] == (0 if covered else 1)


def test_content_block_page_mapping(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    write_json(
        project / "build" / "document" / "block-page-index.json",
        [{"block_id": "block-1", "page": 7}],
    )
    report = build_response_matrix(project)
    crit_row = next(r for r in report["rows"] if r["kind"] == "criterion")
    assert crit_row["pdf_page"] == 7
    assert crit_row["pdf_pages"] == [7]
    assert crit_row["page_source"] == "blocks"
    assert crit_row["page_mapping"] == "content_block"


def test_multi_block_multi_page_pages_retained(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    write_json(
        project / "data" / "content_blocks.json",
        [
            {
                "block_id": "block-1",
                "chapter": "第1章",
                "requirement_ids": ["req-1"],
                "criterion_ids": ["crit-1"],
                "status": "reviewed",
            },
            {
                "block_id": "block-2",
                "chapter": "第5章",
                "requirement_ids": [],
                "criterion_ids": ["crit-1"],
                "status": "reviewed",
            },
        ],
    )
    # 新格式 pages 列表（含重复/乱序）与旧单值 page 混合，矩阵须升序去重保留全部。
    write_json(
        project / "build" / "document" / "block-page-index.json",
        [
            {"block_id": "block-2", "page": 9},
            {"block_id": "block-1", "page": 3, "pages": [3, 3]},
        ],
    )
    report = build_response_matrix(project)
    crit_row = next(r for r in report["rows"] if r["kind"] == "criterion")
    assert crit_row["pdf_pages"] == [3, 9]
    assert crit_row["pdf_page"] == 3
    assert crit_row["page_source"] == "blocks"
    req_row = next(r for r in report["rows"] if r["kind"] == "requirement")
    assert req_row["pdf_pages"] == [3]
    assert req_row["pdf_page"] == 3
    assert req_row["page_source"] == "blocks"


def test_block_index_removed_pages_unavailable_no_chapter_fallback(tmp_path) -> None:
    project = make_analysis_project(tmp_path, unaddressed=False)
    # 章节起始页存在也不可用作响应页回退。
    write_json(
        project / "build" / "document" / "page-index.json",
        [{"chapter_id": "ch1", "title": "工程概况", "start_page": 5}],
    )
    crit_path = project / "data" / "criteria.json"
    crits = json.loads(crit_path.read_text(encoding="utf-8"))
    crits[0]["chapter_id"] = "ch1"
    crits[0]["pdf_page"] = 5
    write_json(crit_path, crits)
    index_path = project / "build" / "document" / "block-page-index.json"
    write_json(index_path, [{"block_id": "block-1", "page": 7}])
    first = build_response_matrix(project)
    first_row = next(r for r in first["rows"] if r["kind"] == "criterion")
    assert first_row["pdf_pages"] == [7]
    assert first_row["page_source"] == "blocks"

    index_path.rename(project / "build" / "document" / "block-page-index.json.bak")
    report = build_response_matrix(project)
    crit_row = next(r for r in report["rows"] if r["kind"] == "criterion")
    req_row = next(r for r in report["rows"] if r["kind"] == "requirement")
    for row in (crit_row, req_row):
        assert row["pdf_page"] is None
        assert row["pdf_pages"] == []
        assert row["page_source"] == "unavailable"
        assert row["page_mapping"] == "unavailable"
