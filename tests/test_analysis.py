"""响应矩阵与覆盖诊断测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.ingest.indexer import index_inputs, source_id_for
from tenderblueprint.requirements.matrix import MatrixError, build_response_matrix
from tenderblueprint.workflow.state import init_project, load_state


@pytest.mark.parametrize("name", ["response-matrix.json", "coverage.json", "response-matrix.csv"])
@pytest.mark.parametrize("persistent", [False, True])
def test_matrix_replacement_handles_windows_sharing(tmp_path, monkeypatch, name, persistent):
    from tenderblueprint.workflow import state

    project = make_analysis_project(tmp_path, unaddressed=False)
    target = project / "analysis" / name
    target.write_bytes(b"previous")
    replace = state.os.replace
    attempts = 0

    def simulate_reader(source, dest):
        nonlocal attempts
        if Path(dest) == target:
            attempts += 1
            if persistent or attempts == 1:
                error = PermissionError("open reader")
                error.winerror = 5
                raise error
        return replace(source, dest)

    monkeypatch.setattr(state.os, "replace", simulate_reader)
    monkeypatch.setattr(state.time, "sleep", lambda delay: None)
    if persistent:
        with pytest.raises(PermissionError, match="open reader"):
            build_response_matrix(project)
        assert target.read_bytes() == b"previous"
        assert 1 < attempts < 10
    else:
        build_response_matrix(project)
        assert attempts == 2
        assert target.read_bytes() != b"previous"
    assert not list(target.parent.glob("*.tmp"))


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


def _init_q2_project(
    root: Path,
    *,
    sources: list[dict],
    evidence: list[dict],
    requirements: list[dict],
    criteria: list[dict],
    blocks: list[dict],
    block_pages: dict[str, list[int]] | None = None,
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    init_project(root, name="Q2哈希绑定测试")
    write_json(root / "data" / "sources.json", sources)
    write_json(root / "data" / "evidence.json", evidence)
    write_json(root / "data" / "requirements.json", requirements)
    write_json(root / "data" / "criteria.json", criteria)
    write_json(root / "data" / "content_blocks.json", blocks)
    write_json(root / "data" / "conflicts.json", [])
    write_json(root / "data" / "open_questions.json", [])
    write_json(root / "data" / "missing_data.json", [])
    if block_pages:
        write_json(
            root / "build" / "document" / "block-page-index.json",
            [{"block_id": bid, "pages": pages} for bid, pages in block_pages.items()],
        )


def _read_matrix(root: Path) -> dict:
    return json.loads(
        (root / "analysis" / "response-matrix.json").read_text(encoding="utf-8")
    )


def _run_analyze(project: Path, capsys, strict: bool = True) -> int:
    argv = ["analyze", "--project", str(project), "--json"]
    if strict:
        argv.insert(-1, "--strict")
    code = main(argv)
    capsys.readouterr()
    return code


def test_mira_q2_confirmed_hash_mismatch_blocks_coverage_and_recovers(tmp_path, capsys) -> None:
    project = tmp_path / "project"
    input_path = project / "input" / "tender.txt"
    original = b"q2 baseline native input\n"
    project.mkdir(parents=True, exist_ok=True)
    input_path.parent.mkdir(parents=True, exist_ok=True)
    input_path.write_bytes(original)
    digest = hashlib.sha256(original).hexdigest()
    source_id = source_id_for("input/tender.txt")
    _init_q2_project(
        project,
        sources=[
            {
                "source_id": source_id,
                "path": "input/tender.txt",
                "type": "txt",
                "sha256": digest,
                "status": "registered",
            }
        ],
        evidence=[
            {
                "evidence_id": "ev-1",
                "source_id": source_id,
                "source_sha256": digest,
                "locator": {"page": 1},
                "review_status": "verified",
            }
        ],
        requirements=[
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
        ],
        criteria=[
            {
                "criterion_id": "crit-1",
                "rule_text": "施工组织设计完整性",
                "max_score": 10,
                "kind": "subjective",
                "status": "scored",
                "evidence_ids": ["ev-1"],
            }
        ],
        blocks=[
            {
                "block_id": "block-1",
                "chapter": "第1章",
                "requirement_ids": ["req-1"],
                "criterion_ids": ["crit-1"],
                "status": "reviewed",
            }
        ],
        block_pages={"block-1": [2, 5]},
    )

    assert _run_analyze(project, capsys) == 0
    baseline = _read_matrix(project)
    assert baseline["summary"]["blockers"] is False
    assert baseline["summary"]["mandatory_covered"] == 1
    assert baseline["summary"]["mandatory_total"] == 1
    assert baseline["summary"]["criteria_covered"] == 1
    req_row = next(r for r in baseline["rows"] if r["id"] == "req-1")
    crit_row = next(r for r in baseline["rows"] if r["id"] == "crit-1")
    assert req_row["evidence_complete"] is True and req_row["covered"] is True
    assert req_row["pdf_pages"] == [2, 5] and req_row["page_source"] == "blocks"
    assert crit_row["scoreable"] is True and crit_row["pdf_pages"] == [2, 5]
    # 记录基线 ingest 状态，使后续重索引能够识别输入文件已变化。
    index_inputs(project)
    assert _run_analyze(project, capsys) == 0

    tampered = b"q2 changed input without reindex\n"
    input_path.write_bytes(tampered)
    assert _run_analyze(project, capsys) == 1
    report = _read_matrix(project)
    summary = report["summary"]
    assert summary["blockers"] is True
    assert summary["source_file_hash_mismatch"] == 1
    assert summary["mandatory_total"] == 1
    assert summary["mandatory_covered"] == 0
    assert summary["criteria_covered"] == 0
    assert report["evidence_source_missing"] == []
    assert report["evidence_source_hash_mismatch"] == ["ev-1"]
    assert report["evidence_needs_check"] == []
    assert summary["evidence_verified"] == 1
    mismatch_issue = next(
        item for item in report["issues"] if item["code"] == "source_file_hash_mismatch"
    )
    assert mismatch_issue["severity"] == "error"
    assert mismatch_issue["source_id"] == source_id
    detail = report["source_file_hash_mismatch"][0]
    assert detail["expected_sha256"] == digest
    assert detail["actual_sha256"] == hashlib.sha256(tampered).hexdigest()
    req_row = next(r for r in report["rows"] if r["id"] == "req-1")
    crit_row = next(r for r in report["rows"] if r["id"] == "crit-1")
    assert req_row["response_location"] is True
    assert req_row["evidence_complete"] is False
    assert req_row["covered"] is False
    assert req_row["status"] == "verified"
    assert req_row["substantive_verified"] is True
    assert req_row["evidence_ids"] == ["ev-1"]
    assert req_row["pdf_pages"] == [2, 5] and req_row["page_source"] == "blocks"
    assert crit_row["response_location"] is True
    assert crit_row["evidence_complete"] is False
    assert crit_row["scoreable"] is False
    assert crit_row["covered"] is False
    assert crit_row["pdf_pages"] == [2, 5] and crit_row["page_source"] == "blocks"

    # 普通 analyze 保留原退出约定，报告仍显示阻塞。
    assert _run_analyze(project, capsys, strict=False) == 0
    assert _read_matrix(project)["summary"]["blockers"] is True

    # 重索引后旧证据不得自动恢复；重新建立匹配且已核的新证据后才可恢复。
    index_inputs(project)
    evidence_before = json.loads((project / "data" / "evidence.json").read_text(encoding="utf-8"))
    assert evidence_before[0]["review_status"] == "needs_check"
    assert _run_analyze(project, capsys) == 1
    stale = _read_matrix(project)
    assert stale["summary"]["mandatory_covered"] == 0
    assert stale["evidence_needs_check"] == ["ev-1"]
    assert stale["evidence_source_hash_mismatch"] == []

    new_digest = hashlib.sha256(tampered).hexdigest()
    write_json(
        project / "data" / "evidence.json",
        [
            {
                "evidence_id": "ev-2",
                "source_id": source_id,
                "source_sha256": new_digest,
                "locator": {"page": 1},
                "review_status": "verified",
            }
        ],
    )
    req_data = json.loads((project / "data" / "requirements.json").read_text(encoding="utf-8"))
    req_data[0]["evidence_ids"] = ["ev-2"]
    write_json(project / "data" / "requirements.json", req_data)
    crit_data = json.loads((project / "data" / "criteria.json").read_text(encoding="utf-8"))
    crit_data[0]["evidence_ids"] = ["ev-2"]
    write_json(project / "data" / "criteria.json", crit_data)
    assert _run_analyze(project, capsys) == 0
    recovered = _read_matrix(project)
    assert recovered["summary"]["blockers"] is False
    assert recovered["summary"]["mandatory_covered"] == 1
    assert recovered["summary"]["criteria_covered"] == 1
    rec_req = next(r for r in recovered["rows"] if r["id"] == "req-1")
    assert rec_req["covered"] is True and rec_req["substantive_verified"] is True

    # addressed 仍可覆盖，但与 substantive_verified（仅 verified）分列。
    req_data[0]["status"] = "addressed"
    write_json(project / "data" / "requirements.json", req_data)
    assert _run_analyze(project, capsys) == 0
    addressed = _read_matrix(project)
    addressed_req = next(r for r in addressed["rows"] if r["id"] == "req-1")
    assert addressed_req["covered"] is True
    assert addressed_req["substantive_verified"] is False


def test_mira_q2_hash_mismatch_isolation_multi_evidence_and_unreferenced_block(
    tmp_path, capsys
) -> None:
    project = tmp_path / "project"
    (project / "input").mkdir(parents=True, exist_ok=True)
    good = b"q2 good native input\n"
    bad = b"q2 bad native input\n"
    unused = b"q2 unused native input\n"
    (project / "input" / "good.txt").write_bytes(good)
    (project / "input" / "bad.txt").write_bytes(bad)
    (project / "input" / "unused.txt").write_bytes(unused)
    good_sha = hashlib.sha256(good).hexdigest()
    bad_sha = hashlib.sha256(bad).hexdigest()
    unused_sha = hashlib.sha256(unused).hexdigest()
    _init_q2_project(
        project,
        sources=[
            {"source_id": "src-good", "path": "input/good.txt", "type": "txt", "sha256": good_sha, "status": "registered"},
            {"source_id": "src-bad", "path": "input/bad.txt", "type": "txt", "sha256": bad_sha, "status": "registered"},
            {"source_id": "src-unused", "path": "input/unused.txt", "type": "txt", "sha256": unused_sha, "status": "registered"},
        ],
        evidence=[
            {"evidence_id": "ev-good", "source_id": "src-good", "source_sha256": good_sha, "locator": {"page": 1}, "review_status": "verified"},
            {"evidence_id": "ev-bad", "source_id": "src-bad", "source_sha256": bad_sha, "locator": {"page": 1}, "review_status": "verified"},
            {"evidence_id": "ev-unused", "source_id": "src-unused", "source_sha256": unused_sha, "locator": {"page": 1}, "review_status": "verified"},
        ],
        requirements=[
            {"req_id": "req-good", "text": "正常来源要求", "category": "MAND", "mandatory": True, "applicability": "applicable", "status": "verified", "evidence_ids": ["ev-good"], "target_section": "第1章"},
            {"req_id": "req-bad", "text": "失效来源要求", "category": "MAND", "mandatory": True, "applicability": "applicable", "status": "verified", "evidence_ids": ["ev-bad"], "target_section": "第2章"},
            {"req_id": "req-multi", "text": "多证据要求", "category": "MAND", "mandatory": True, "applicability": "applicable", "status": "verified", "evidence_ids": ["ev-good", "ev-bad"], "target_section": "第3章"},
        ],
        criteria=[
            {"criterion_id": "crit-good", "rule_text": "正常评分项", "max_score": 10, "kind": "subjective", "status": "scored", "evidence_ids": ["ev-good"]},
            {"criterion_id": "crit-bad", "rule_text": "失效评分项", "max_score": 10, "kind": "subjective", "status": "scored", "evidence_ids": ["ev-bad"]},
            {"criterion_id": "crit-multi", "rule_text": "多证据评分项", "max_score": 10, "kind": "subjective", "status": "scored", "evidence_ids": ["ev-good", "ev-bad"]},
        ],
        blocks=[
            {"block_id": "block-good", "chapter": "第1章", "requirement_ids": ["req-good"], "criterion_ids": ["crit-good"], "status": "reviewed"},
            {"block_id": "block-bad", "chapter": "第2章", "requirement_ids": ["req-bad"], "criterion_ids": ["crit-bad"], "status": "reviewed"},
            {"block_id": "block-multi", "chapter": "第3章", "requirement_ids": ["req-multi"], "criterion_ids": ["crit-multi"], "status": "reviewed"},
        ],
    )
    assert _run_analyze(project, capsys) == 0
    assert _read_matrix(project)["summary"]["blockers"] is False
    (project / "input" / "bad.txt").write_bytes(b"q2 bad input changed\n")
    assert _run_analyze(project, capsys) == 1
    report = _read_matrix(project)
    summary = report["summary"]
    assert summary["blockers"] is True
    assert summary["source_file_hash_mismatch"] == 1
    assert summary["mandatory_covered"] == 1
    assert summary["criteria_covered"] == 1
    assert report["evidence_source_hash_mismatch"] == ["ev-bad"]
    rows = {r["id"]: r for r in report["rows"]}
    assert rows["req-good"]["evidence_complete"] is True and rows["req-good"]["covered"] is True
    assert rows["req-bad"]["evidence_complete"] is False and rows["req-bad"]["covered"] is False
    assert rows["req-multi"]["evidence_complete"] is False and rows["req-multi"]["covered"] is False
    assert rows["crit-good"]["scoreable"] is True
    assert rows["crit-bad"]["scoreable"] is False
    assert rows["crit-multi"]["scoreable"] is False

    # 未关联证据/要求的已确认哈希差异仍有全局阻断；正常来源不受污染。
    (project / "input" / "unused.txt").write_bytes(b"q2 unused input changed\n")
    assert _run_analyze(project, capsys) == 1
    report = _read_matrix(project)
    assert report["summary"]["blockers"] is True
    assert report["summary"]["source_file_hash_mismatch"] == 2
    assert report["evidence_source_hash_mismatch"] == ["ev-bad", "ev-unused"]
    rows = {r["id"]: r for r in report["rows"]}
    assert rows["req-good"]["covered"] is True
    assert rows["crit-good"]["scoreable"] is True


def test_mira_q2_missing_file_warning_and_original_unreviewed_rules(tmp_path, capsys) -> None:
    project = tmp_path / "project"
    digest = hashlib.sha256(b"declared but missing content").hexdigest()
    _init_q2_project(
        project,
        sources=[
            {
                "source_id": "src-1",
                "path": "input/tender.txt",
                "type": "txt",
                "sha256": digest,
                "status": "registered",
            }
        ],
        evidence=[
            {
                "evidence_id": "ev-1",
                "source_id": "src-1",
                "source_sha256": digest,
                "locator": {"page": 1},
                "review_status": "verified",
            }
        ],
        requirements=[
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
        ],
        criteria=[
            {
                "criterion_id": "crit-1",
                "rule_text": "施工组织设计完整性",
                "max_score": 10,
                "kind": "subjective",
                "status": "scored",
                "evidence_ids": ["ev-1"],
            }
        ],
        blocks=[
            {
                "block_id": "block-1",
                "chapter": "第1章",
                "requirement_ids": ["req-1"],
                "criterion_ids": ["crit-1"],
                "status": "reviewed",
            }
        ],
    )
    # 仅文件缺失：保留原 warning 契约，不升级为哈希不符阻断。
    assert _run_analyze(project, capsys) == 0
    report = _read_matrix(project)
    assert report["summary"]["blockers"] is False
    assert report["summary"]["source_file_missing"] == 1
    assert report["summary"]["source_file_hash_mismatch"] == 0
    assert report["summary"]["mandatory_covered"] == 1
    missing_issue = next(i for i in report["issues"] if i["code"] == "source_file_missing")
    assert missing_issue["severity"] == "warning"

    # 文件存在且哈希匹配时，证据未审仍按原规则失效。
    input_path = project / "input" / "tender.txt"
    input_path.parent.mkdir(parents=True, exist_ok=True)
    input_path.write_bytes(b"declared but missing content")
    evidence = json.loads((project / "data" / "evidence.json").read_text(encoding="utf-8"))
    evidence[0]["review_status"] = "needs_check"
    write_json(project / "data" / "evidence.json", evidence)
    assert _run_analyze(project, capsys) == 1
    report = _read_matrix(project)
    assert report["summary"]["mandatory_covered"] == 0
    assert report["summary"]["blockers"] is True
    assert report["summary"]["evidence_needs_check"] == 1
    assert report["summary"]["source_file_hash_mismatch"] == 0

    # 来源登记明确 missing 仍按 evidence_source_missing 失效，不混作哈希不符。
    evidence[0]["review_status"] = "verified"
    write_json(project / "data" / "evidence.json", evidence)
    sources = json.loads((project / "data" / "sources.json").read_text(encoding="utf-8"))
    sources[0]["status"] = "missing"
    write_json(project / "data" / "sources.json", sources)
    assert _run_analyze(project, capsys) == 1
    report = _read_matrix(project)
    assert report["summary"]["mandatory_covered"] == 0
    assert report["summary"]["blockers"] is True
    assert report["evidence_source_missing"] == ["ev-1"]
    assert report["summary"]["source_file_hash_mismatch"] == 0
    assert report["evidence_source_hash_mismatch"] == []


def test_mira_q2_duplicate_source_id_hash_mismatch_order_invariant(
    tmp_path, capsys
) -> None:
    project = tmp_path / "project"
    (project / "input").mkdir(parents=True, exist_ok=True)
    shared = b"q2 shared duplicate source content\n"
    (project / "input" / "a.txt").write_bytes(shared)
    (project / "input" / "b.txt").write_bytes(shared)
    digest = hashlib.sha256(shared).hexdigest()

    def source_entry(path: str) -> dict:
        return {
            "source_id": "src-dup",
            "path": path,
            "type": "txt",
            "sha256": digest,
            "status": "registered",
        }

    _init_q2_project(
        project,
        sources=[source_entry("input/a.txt"), source_entry("input/b.txt")],
        evidence=[
            {
                "evidence_id": "ev-1",
                "source_id": "src-dup",
                "source_sha256": digest,
                "locator": {"page": 1},
                "review_status": "verified",
            }
        ],
        requirements=[
            {
                "req_id": "req-1",
                "text": "重复来源ID要求",
                "category": "MAND",
                "mandatory": True,
                "applicability": "applicable",
                "status": "verified",
                "evidence_ids": ["ev-1"],
                "target_section": "第1章",
            }
        ],
        criteria=[
            {
                "criterion_id": "crit-1",
                "rule_text": "重复来源ID评分项",
                "max_score": 10,
                "kind": "subjective",
                "status": "scored",
                "evidence_ids": ["ev-1"],
            }
        ],
        blocks=[
            {
                "block_id": "block-1",
                "chapter": "第1章",
                "requirement_ids": ["req-1"],
                "criterion_ids": ["crit-1"],
                "status": "reviewed",
            }
        ],
    )
    assert _run_analyze(project, capsys) == 0
    baseline = _read_matrix(project)
    assert baseline["summary"]["blockers"] is False
    assert baseline["summary"]["mandatory_covered"] == 1
    assert baseline["summary"]["criteria_covered"] == 1

    changed = b"q2 changed duplicate source file b\n"
    (project / "input" / "b.txt").write_bytes(changed)
    outcomes = []
    for paths in (
        ("input/a.txt", "input/b.txt"),
        ("input/b.txt", "input/a.txt"),
    ):
        write_json(
            project / "data" / "sources.json",
            [source_entry(path) for path in paths],
        )
        code = _run_analyze(project, capsys)
        report = _read_matrix(project)
        summary = report["summary"]
        assert code == 1
        assert summary["blockers"] is True
        assert summary["source_file_hash_mismatch"] == 1
        assert summary["mandatory_total"] == 1
        assert summary["mandatory_covered"] == 0
        assert summary["criteria_covered"] == 0
        assert report["evidence_source_hash_mismatch"] == ["ev-1"]
        assert [item["path"] for item in report["source_file_hash_mismatch"]] == [
            "input/b.txt"
        ]
        rows = {row["id"]: row for row in report["rows"]}
        assert rows["req-1"]["evidence_complete"] is False
        assert rows["req-1"]["covered"] is False
        assert rows["crit-1"]["evidence_complete"] is False
        assert rows["crit-1"]["scoreable"] is False
        outcomes.append(
            (
                code,
                summary["blockers"],
                summary["mandatory_covered"],
                summary["criteria_covered"],
                rows["crit-1"]["scoreable"],
                [item["path"] for item in report["source_file_hash_mismatch"]],
            )
        )
    assert outcomes[0] == outcomes[1]


def test_mira_q2_unreferenced_source_only_hash_mismatch_blocks(tmp_path, capsys) -> None:
    project = tmp_path / "project"
    (project / "input").mkdir(parents=True, exist_ok=True)
    good = b"q2 good referenced source\n"
    unused = b"q2 unused source before change\n"
    (project / "input" / "good.txt").write_bytes(good)
    (project / "input" / "unused.txt").write_bytes(unused)
    good_sha = hashlib.sha256(good).hexdigest()
    unused_sha = hashlib.sha256(unused).hexdigest()
    _init_q2_project(
        project,
        sources=[
            {
                "source_id": "src-good",
                "path": "input/good.txt",
                "type": "txt",
                "sha256": good_sha,
                "status": "registered",
            },
            {
                "source_id": "src-unused",
                "path": "input/unused.txt",
                "type": "txt",
                "sha256": unused_sha,
                "status": "registered",
            },
        ],
        evidence=[
            {
                "evidence_id": "ev-good",
                "source_id": "src-good",
                "source_sha256": good_sha,
                "locator": {"page": 1},
                "review_status": "verified",
            },
            {
                "evidence_id": "ev-unused",
                "source_id": "src-unused",
                "source_sha256": unused_sha,
                "locator": {"page": 1},
                "review_status": "verified",
            },
        ],
        requirements=[
            {
                "req_id": "req-good",
                "text": "正常强制要求",
                "category": "MAND",
                "mandatory": True,
                "applicability": "applicable",
                "status": "verified",
                "evidence_ids": ["ev-good"],
                "target_section": "第1章",
            }
        ],
        criteria=[
            {
                "criterion_id": "crit-good",
                "rule_text": "正常评分项",
                "max_score": 10,
                "kind": "subjective",
                "status": "scored",
                "evidence_ids": ["ev-good"],
            }
        ],
        blocks=[
            {
                "block_id": "block-good",
                "chapter": "第1章",
                "requirement_ids": ["req-good"],
                "criterion_ids": ["crit-good"],
                "status": "reviewed",
            }
        ],
    )
    assert _run_analyze(project, capsys) == 0
    baseline = _read_matrix(project)
    assert baseline["summary"]["blockers"] is False
    assert baseline["summary"]["mandatory_covered"] == 1
    assert baseline["summary"]["criteria_covered"] == 1

    # 仅未关联任何要求/评分项的来源文件发生变化，也必须独立触发全局阻断。
    (project / "input" / "unused.txt").write_bytes(b"q2 unused source after change\n")
    assert _run_analyze(project, capsys) == 1
    report = _read_matrix(project)
    summary = report["summary"]
    assert summary["blockers"] is True
    assert summary["source_file_hash_mismatch"] == 1
    assert report["evidence_source_hash_mismatch"] == ["ev-unused"]
    assert summary["mandatory_total"] == 1
    assert summary["mandatory_covered"] == 1
    assert summary["criteria_covered"] == 1
    rows = {row["id"]: row for row in report["rows"]}
    assert rows["req-good"]["evidence_complete"] is True
    assert rows["req-good"]["covered"] is True
    assert rows["crit-good"]["scoreable"] is True
    assert report["source_file_hash_mismatch"][0]["path"] == "input/unused.txt"
