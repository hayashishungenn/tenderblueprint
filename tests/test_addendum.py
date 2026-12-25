"""补遗/答疑条目确定性校验测试（T09/A11）。

输入均为 Agent 提供的合成 JSON；跨页评分表只按页码范围拼接文本层
校验摘录，并显式标 needs_check/not_implemented，不做 PDF 表格抽取。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.ingest.indexer import index_inputs
from tenderblueprint.requirements.addendum import (
    AddendumError,
    apply_addendums,
)
from tenderblueprint.workflow.state import init_project
from tenderblueprint.requirements.matrix import MatrixError, build_response_matrix


SOURCE_ID = "src-tender"
PAGE_1 = "3.2.1 施工组织设计应包含进度计划、资源配置和总平面布置。"
PAGE_2 = "补遗：将第3.2.1条总平面布置改为施工总平面动态管理。"
PAGE_3 = "评分表（续上页）：施工方案 10 分，表头跨页。"
PAGE_4 = "进度计划 5 分，质量保证 5 分，评分表续表结束。"
BASE_TEXT = "施工组织设计应包含进度计划、资源配置和总平面布置"


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def make_project(tmp_path: Path) -> Path:
    init_project(tmp_path, name="补遗校验测试")
    write_json(
        tmp_path / "data" / "sources.json",
        [
            {
                "source_id": SOURCE_ID,
                "path": "input/tender.txt",
                "type": "txt",
                "sha256": hashlib.sha256(b"tender").hexdigest(),
                "page_count": 4,
                "status": "registered",
            }
        ],
    )
    pages = []
    for page, content in ((1, PAGE_1), (2, PAGE_2), (3, PAGE_3), (4, PAGE_4)):
        rel = tmp_path / "analysis" / "text" / SOURCE_ID / f"p{page:04d}.txt"
        rel.parent.mkdir(parents=True, exist_ok=True)
        rel.write_text(content, encoding="utf-8")
        pages.append(
            {
                "page": page,
                "chars": len(content),
                "text_path": rel.relative_to(tmp_path).as_posix(),
            }
        )
    write_json(
        tmp_path / "analysis" / "index.json",
        {
            "sources": [
                {
                    "source_id": SOURCE_ID,
                    "path": "input/tender.txt",
                    "type": "txt",
                    "page_count": 4,
                    "pages": pages,
                }
            ]
        },
    )
    write_json(
        tmp_path / "data" / "requirements.json",
        [
            {
                "req_id": "req-base-1",
                "text": BASE_TEXT,
                "category": "REQ",
                "mandatory": True,
                "applicability": "applicable",
                "status": "open",
                "source_id": SOURCE_ID,
                "locator": {"page": 1, "clause": "3.2.1"},
                "version": "1",
                "evidence_ids": [],
            },
            {
                "req_id": "req-score-1",
                "text": "施工方案 10 分",
                "category": "SCORE",
                "mandatory": False,
                "applicability": "applicable",
                "status": "open",
                "source_id": SOURCE_ID,
                "locator": {"page": 3, "clause": "评分表"},
                "version": "1",
                "max_score": 10,
                "evidence_ids": [],
            },
            {
                "req_id": "req-del-1",
                "text": "旧版临时设施平面布置要求",
                "category": "REQ",
                "mandatory": False,
                "applicability": "applicable",
                "status": "open",
                "source_id": SOURCE_ID,
                "locator": {"page": 1, "clause": "4.1"},
                "version": "1",
                "evidence_ids": [],
            },
        ],
    )
    return tmp_path


def requirements_by_id(project: Path) -> dict[str, dict]:
    return {r["req_id"]: r for r in read_json(project / "data" / "requirements.json")}


def replace_entry(**overrides) -> dict:
    entry = {
        "source_id": SOURCE_ID,
        "base_requirement_id": "req-base-1",
        "locator": {"page": 2, "clause": "补遗1"},
        "excerpt": "将第3.2.1条总平面布置改为施工总平面动态管理",
        "action": "replace",
        "new_text": "施工组织设计应包含进度计划、资源配置和施工总平面动态管理",
    }
    entry.update(overrides)
    return entry


def write_addendums(tmp_path: Path, entries: list, name: str = "addendum.json") -> Path:
    path = tmp_path / name
    write_json(path, {"batch": "add-1", "source_id": SOURCE_ID, "addendums": entries})
    return path


def test_replace_version_chain(tmp_path) -> None:
    project = make_project(tmp_path)
    first = write_addendums(tmp_path, [replace_entry()], "a1.json")
    report = apply_addendums(project, first, commit=True)
    assert report["committed"] is True
    assert report["counts"]["verified"] == 1
    entry = report["entries"][0]
    assert entry["excerpt_verified"] is True
    reqs = requirements_by_id(project)
    new_id = entry["new_req_id"]
    assert reqs["req-base-1"]["superseded_by"] == new_id
    assert reqs[new_id]["supersedes"] == "req-base-1"
    assert reqs[new_id]["version"] == "2"
    assert reqs[new_id]["category"] == "REQ"
    assert reqs[new_id]["mandatory"] is True
    assert (project / "analysis" / "addendum-report.json").is_file()
    evidence = read_json(project / "data" / "evidence.json")
    assert any(e["evidence_id"] == entry["evidence_id"] for e in evidence)

    second = write_addendums(
        tmp_path,
        [
            replace_entry(
                base_requirement_id=new_id,
                locator={"page": 2, "clause": "答疑1"},
                excerpt="施工总平面动态管理",
                new_text="施工组织设计应包含进度计划、资源配置、施工总平面动态管理并附变更记录",
            )
        ],
        "a2.json",
    )
    report2 = apply_addendums(project, second, commit=True)
    third_id = report2["entries"][0]["new_req_id"]
    reqs = requirements_by_id(project)
    assert reqs[new_id]["superseded_by"] == third_id
    assert reqs[third_id]["supersedes"] == new_id
    assert reqs[third_id]["version"] == "3"


def test_cross_page_scoring_table_synthetic_candidate(tmp_path) -> None:
    project = make_project(tmp_path)
    batch = write_addendums(
        tmp_path,
        [
            {
                "source_id": SOURCE_ID,
                "base_requirement_id": "req-score-1",
                "locator": {"page_start": 3, "page_end": 4, "clause": "评分表"},
                "excerpt": "施工方案 10 分，表头跨页。进度计划 5 分",
                "action": "replace",
                "new_text": "施工方案 10 分，进度计划 5 分（补遗更正）",
                "category": "SCORE",
                "max_score": 15,
            }
        ],
    )
    report = apply_addendums(project, batch)
    entry = report["entries"][0]
    assert entry["status"] == "needs_check"
    assert entry["cross_page"] is True
    assert entry["table_boundary"] == "not_implemented"
    assert entry["excerpt_verified"] is True
    assert {w["code"] for w in entry["warnings"]} >= {"cross_page_table_manual_check"}
    assert "cross_page_table_structure_extraction" in report["not_implemented"]
    assert "req-score-1" in requirements_by_id(project)
    assert requirements_by_id(project)["req-score-1"].get("superseded_by") is None

    with pytest.raises(AddendumError) as exc:
        apply_addendums(project, batch, commit=True)
    assert exc.value.code == "no_verified_addendums"

    committed = apply_addendums(project, batch, commit=True, allow_needs_check=True)
    assert committed["imported"] == 1
    reqs = requirements_by_id(project)
    assert reqs["req-score-1"]["superseded_by"] == committed["entries"][0]["new_req_id"]


def test_illegal_action_and_missing_target_and_excerpt(tmp_path) -> None:
    project = make_project(tmp_path)
    before = read_json(project / "data" / "requirements.json")
    batch = write_addendums(
        tmp_path,
        [
            replace_entry(action="modify"),
            replace_entry(base_requirement_id="req-nope"),
            replace_entry(
                excerpt="这段摘录在补遗原文中不存在",
                locator={"page": 2, "clause": "补遗X"},
            ),
            replace_entry(
                new_text="",
                locator={"page": 2, "clause": "补遗Y"},
                excerpt="施工总平面动态管理",
            ),
        ],
    )
    report = apply_addendums(project, batch)
    codes = {i["code"] for i in report["issues"]}
    assert {"action_invalid", "target_unknown", "excerpt_not_found", "new_text_missing"} <= codes
    assert report["counts"]["rejected"] == 4

    with pytest.raises(AddendumError) as exc:
        apply_addendums(project, batch, commit=True)
    assert exc.value.code == "addendums_rejected"
    assert read_json(project / "data" / "requirements.json") == before
    assert (project / "analysis" / "addendum-report.json").is_file()


def test_unknown_source_rejected(tmp_path) -> None:
    project = make_project(tmp_path)
    batch = write_addendums(tmp_path, [replace_entry(source_id="src-unknown")])
    report = apply_addendums(project, batch)
    assert report["entries"][0]["status"] == "rejected"
    assert {i["code"] for i in report["issues"]} == {"source_unknown"}


def test_delete_retains_record_and_audit(tmp_path) -> None:
    project = make_project(tmp_path)
    batch = write_addendums(
        tmp_path,
        [
            {
                "source_id": SOURCE_ID,
                "supersedes": "req-del-1",
                "locator": {"page": 2, "clause": "补遗2"},
                "excerpt": "将第3.2.1条总平面布置改为施工总平面动态管理",
                "action": "delete",
            }
        ],
    )
    report = apply_addendums(project, batch, commit=True)
    assert report["imported"] == 1
    reqs = requirements_by_id(project)
    assert "req-del-1" in reqs
    assert reqs["req-del-1"]["status"] == "missing_source"
    assert reqs["req-del-1"]["deleted_by_addendum"] == report["entries"][0]["addendum_id"]
    assert "补遗删除" in reqs["req-del-1"].get("notes", "")
    conflicts = read_json(project / "data" / "conflicts.json")
    matches = [c for c in conflicts if "req-del-1" in (c.get("requirement_ids") or [])]
    assert len(matches) == 1
    assert matches[0]["status"] == "open"
    assert report["audit_trail"][0]["target_req_id"] == "req-del-1"
    assert report["audit_trail"][0]["action"] == "delete"


def test_add_creates_requirement(tmp_path) -> None:
    project = make_project(tmp_path)
    batch = write_addendums(
        tmp_path,
        [
            {
                "source_id": SOURCE_ID,
                "locator": {"page": 2, "clause": "答疑2"},
                "excerpt": "改为施工总平面动态管理",
                "action": "add",
                "new_text": "施工总平面应实行动态管理并留存变更记录",
            }
        ],
    )
    report = apply_addendums(project, batch, commit=True)
    new_id = report["entries"][0]["new_req_id"]
    reqs = requirements_by_id(project)
    assert reqs[new_id]["text"] == "施工总平面应实行动态管理并留存变更记录"
    assert reqs[new_id]["version"] == "1"
    assert "supersedes" not in reqs[new_id]


def test_pending_parent_blocks_child_until_explicitly_allowed(tmp_path) -> None:
    root = make_project(tmp_path)
    parent = replace_entry(merged_cells=True)
    trial = apply_addendums(root, write_addendums(root, [parent]))
    pid = trial["entries"][0]["new_req_id"]
    child = replace_entry(base_requirement_id=pid, new_text="增加其他内容")
    batch = write_addendums(root, [parent, child])
    before = requirements_by_id(root)
    with pytest.raises(AddendumError, match="补遗校验失败"):
        apply_addendums(root, batch, commit=True)
    assert requirements_by_id(root) == before
    report = apply_addendums(root, batch, commit=True, allow_needs_check=True)
    assert report["imported"] == 2
    latest = requirements_by_id(root)[report["entries"][1]["new_req_id"]]
    assert latest["mandatory"] is True and latest["category"] == "REQ"
    assert latest["supersedes"] == pid


@pytest.mark.parametrize("overrides", [
    {"locator": {"page": 1, "page_start": 2, "page_end": 2}},
    {"locator": {"start_page": 1, "page_start": 2}},
    {"locator": {"page": 2}, "page": 1},
    {"locator": {"page": 2, "pages": [1, 2]}},
    {"locator": {"page": 2, "page_end": 0}},
    {"locator": {"page": 2, "page_end": 1}},
])
def test_conflicting_locator_rejected(tmp_path, overrides):
    root = make_project(tmp_path)
    batch = write_addendums(root, [replace_entry(**overrides)])
    entry = apply_addendums(root, batch)["entries"][0]
    assert entry["status"] == "rejected"
    assert not entry["evidence_id"]


def test_page_range_roundtrip_and_identity(tmp_path):
    root = make_project(tmp_path)
    def batch(locator):
        return write_addendums(root, [replace_entry(locator=locator)])
    single = apply_addendums(root, batch({"page": 2}))["entries"][0]
    assert single["evidence_id"] == apply_addendums(
        root, batch({"pages": ["2"]}))["entries"][0]["evidence_id"]
    report = apply_addendums(root, batch({"page": 2, "end_page": "3"}),
                             commit=True, allow_needs_check=True)
    entry = report["entries"][0]
    assert entry["evidence_id"] != single["evidence_id"]
    assert entry["status"] == "needs_check"
    saved = read_json(root / "data/evidence.json")[0]
    assert saved["locator"] == entry["locator"] == {"page": 2, "page_start": 2, "page_end": 3}


def test_replayed_chain_preserves_latest_version_and_only_counts_leaf(tmp_path):
    root = make_project(tmp_path)
    batch = write_addendums(root, [replace_entry()], "first.json")
    first = apply_addendums(root, batch, commit=True)["entries"][0]["new_req_id"]
    child = replace_entry(base_requirement_id=first, new_text="增加其他内容")
    second = apply_addendums(root, write_addendums(root, [child]), commit=True)
    latest = second["entries"][0]["new_req_id"]
    before = requirements_by_id(root)
    replayed = apply_addendums(root, batch, commit=True)
    assert replayed["imported"] == 0
    assert requirements_by_id(root) == before
    assert before[first]["superseded_by"] == latest
    matrix = build_response_matrix(root)
    assert matrix["summary"]["mandatory_total"] == 1
    assert [r["req_id"] for r in matrix["unaddressed_mandatory"]] == [latest]
    changed = write_addendums(root, [replace_entry(new_text="非法分叉")])
    with pytest.raises(AddendumError):
        apply_addendums(root, changed, commit=True)
    before[latest]["superseded_by"] = latest
    write_json(root / "data/requirements.json", list(before.values()))
    with pytest.raises(MatrixError):
        build_response_matrix(root)


def test_corrupted_json_raises(tmp_path) -> None:
    project = make_project(tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text("{损坏的 JSON", encoding="utf-8")
    with pytest.raises(AddendumError) as exc:
        apply_addendums(project, bad)
    assert exc.value.code == "addendum_unreadable"


Q1_ADDENDUM_MARKER = "合成标记-Q1-7F3A9C"
Q1_ADDENDUM_TEXT = f"第二页补遗原文：施工总平面动态管理由补遗确认-{Q1_ADDENDUM_MARKER}。"


def _make_q1_addendum_pdf(project: Path) -> None:
    typ = project / "build" / "mira_q1_addendum.typ"
    typ.parent.mkdir(parents=True, exist_ok=True)
    typ.write_text(
        '#set page(paper: "a4")\n'
        '#set text(font: ("SimSun", "Source Han Sans"), size: 12pt, lang: "zh")\n'
        "第一页通用说明，不包含补遗标记。\n#pagebreak()\n"
        f"{Q1_ADDENDUM_TEXT}\n",
        encoding="utf-8",
    )
    subprocess.run(
        [
            "typst",
            "compile",
            str(typ),
            str(project / "input" / "tender.pdf"),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    with (project / "input" / "blank.pdf").open("wb") as fh:
        writer.write(fh)


def test_mira_q1_addendum_native_pdf_index_verification(tmp_path) -> None:
    project = tmp_path / "project"
    init_project(project, name="Q1原生PDF补遗")
    _make_q1_addendum_pdf(project)
    index_inputs(project)
    sources = read_json(project / "data" / "sources.json")
    by_path = {item["path"]: item for item in sources}
    source_id = by_path["input/tender.pdf"]["source_id"]
    blank_id = by_path["input/blank.pdf"]["source_id"]

    write_json(
        project / "data" / "requirements.json",
        [
            {
                "req_id": "req-mira-q1-base",
                "text": "第一页通用说明要求，原文不包含补遗标记。",
                "category": "REQ",
                "mandatory": True,
                "applicability": "applicable",
                "status": "open",
                "source_id": source_id,
                "locator": {"page": 1, "clause": "1.1"},
                "version": "1",
                "evidence_ids": [],
            }
        ],
    )

    def addendum_entry(**overrides) -> dict:
        entry = {
            "source_id": source_id,
            "base_requirement_id": "req-mira-q1-base",
            "locator": {"page": 2, "clause": "补遗1"},
            "excerpt": Q1_ADDENDUM_TEXT,
            "action": "replace",
            "new_text": "补遗后要求：施工总平面实行动态管理并留存变更记录。",
        }
        entry.update(overrides)
        return entry

    correct_batch = write_addendums(project, [addendum_entry()], "mira_q1_correct.json")
    correct = apply_addendums(project, correct_batch)
    assert correct["counts"]["rejected"] == 0
    assert correct["counts"]["needs_check"] == 0
    assert correct["counts"]["verified"] == 1
    correct_entry = correct["entries"][0]
    assert correct_entry["status"] == "verified"
    assert correct_entry["excerpt_verified"] is True
    assert correct_entry["evidence_id"]

    wrong_batch = write_addendums(
        project,
        [addendum_entry(locator={"page": 1, "clause": "补遗错页"})],
        "mira_q1_wrong_page.json",
    )
    wrong = apply_addendums(project, wrong_batch)
    wrong_entry = wrong["entries"][0]
    assert wrong_entry["status"] == "rejected"
    assert wrong_entry["excerpt_verified"] is False
    assert any(issue["code"] == "excerpt_not_found" for issue in wrong["issues"])

    blank_batch = write_addendums(
        project,
        [
            {
                "source_id": blank_id,
                "action": "add",
                "locator": {"page": 1, "clause": "答疑空白"},
                "excerpt": "空白页补遗摘录无法验证原文",
                "new_text": "空白页补遗新增要求文本。",
            }
        ],
        "mira_q1_blank.json",
    )
    blank = apply_addendums(project, blank_batch)
    blank_entry = blank["entries"][0]
    assert blank_entry["status"] == "needs_check"
    assert blank_entry["excerpt_verified"] is False
    assert any(
        warning["code"] == "excerpt_unverifiable"
        for warning in blank_entry["warnings"]
    )

    committed = apply_addendums(project, correct_batch, commit=True)
    assert committed["imported"] == 1
    reqs = requirements_by_id(project)
    assert reqs["req-mira-q1-base"]["superseded_by"] == committed["entries"][0]["new_req_id"]
    evidence = read_json(project / "data" / "evidence.json")
    assert any(
        item["evidence_id"] == committed["entries"][0]["evidence_id"]
        and item["review_status"] == "verified"
        for item in evidence
    )
