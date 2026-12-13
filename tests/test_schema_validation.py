"""JSON Schema 与项目数据引用完整性测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import jsonschema
import pytest

from tenderblueprint.cli import main
from tenderblueprint.schema import SCHEMAS, load_schema, validate_document, validate_project
from tenderblueprint.workflow.state import init_project, load_state, save_state


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def build_project(tmp_path: Path) -> Path:
    init_project(tmp_path, name="测试项目")
    payload = b"%PDF-1.4 synthetic tender for tests"
    input_file = tmp_path / "input" / "tender.pdf"
    input_file.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()

    state = load_state(tmp_path)
    state["inputs"] = [
        {"source_id": "src-1", "path": "input/tender.pdf", "sha256": digest}
    ]
    save_state(tmp_path, state)

    write_json(
        tmp_path / "data" / "sources.json",
        [
            {
                "source_id": "src-1",
                "path": "input/tender.pdf",
                "type": "pdf",
                "sha256": digest,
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
                "locator": {"page": 12, "clause": "3.2"},
                "excerpt": "投标人应提供施工组织设计",
                "confidence": 0.95,
                "review_status": "verified",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "requirements.json",
        [
            {
                "req_id": "req-1",
                "text": "提供完整的施工组织设计",
                "category": "MAND",
                "mandatory": True,
                "applicability": "applicable",
                "status": "open",
                "evidence_ids": ["ev-1"],
            }
        ],
    )
    write_json(
        tmp_path / "data" / "criteria.json",
        [
            {
                "criterion_id": "crit-1",
                "rule_text": "施工组织设计完整性",
                "max_score": 10,
                "kind": "subjective",
                "evidence_ids": ["ev-1"],
                "status": "scored",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "engineering_facts.json",
        [
            {
                "fact_id": "fact-1",
                "value": 3.5,
                "unit": "m",
                "discipline": "hvac",
                "status": "confirmed",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "content_blocks.json",
        [
            {
                "block_id": "block-1",
                "chapter": "第1章 工程概况",
                "requirement_ids": ["req-1"],
                "criterion_ids": ["crit-1"],
                "fact_ids": ["fact-1"],
                "status": "draft",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "issues.json",
        [
            {
                "issue_id": "issue-1",
                "priority": "P1",
                "description": "缺少设备进场路线图",
                "status": "open",
                "criterion_id": "crit-1",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "boq_items.json",
        [
            {
                "item_id": "boq-1",
                "description": "冷冻水管道安装",
                "quantity": 120.5,
                "unit": "m",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "model_sources.json",
        [
            {
                "model_id": "model-1",
                "name": "合成建筑模型",
                "format": "IFC",
                "source_path": "input/model.ifc",
                "sha256": digest,
                "units": "m",
                "coordinate_system": "local",
                "parse_capability": "unverified",
                "status": "registered",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "model_revisions.json",
        [{"revision_id": "rev-1", "model_id": "model-1", "sha256": digest, "status": "current"}],
    )
    write_json(
        tmp_path / "data" / "model_elements.json",
        [
            {
                "element_id": "el-1",
                "model_id": "model-1",
                "revision_id": "rev-1",
                "native_id": "GUID-1",
                "element_type": "IfcWall",
                "source_status": "native",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "model_links.json",
        [
            {
                "link_id": "link-1",
                "model_element_id": "el-1",
                "target_type": "boq",
                "target_id": "boq-1",
                "method": "manual",
                "status": "proposed",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "conflicts.json",
        [
            {
                "conflict_id": "conf-1",
                "topic": "补遗与评分表分值不一致",
                "kind": "scoring_rule",
                "source_ids": ["src-1"],
                "evidence_ids": ["ev-1"],
                "requirement_ids": ["req-1"],
                "status": "resolved",
                "severity": "P1",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "open_questions.json",
        [
            {
                "question_id": "q-1",
                "topic": "工期",
                "question": "开竣工日期以哪份文件为准？",
                "blocking": False,
                "requirement_ids": ["req-1"],
                "status": "open",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "missing_data.json",
        [{"missing_id": "miss-1", "description": "地勘报告", "status": "requested"}],
    )
    write_json(
        tmp_path / "data" / "infographic_assets.json",
        [
            {
                "infographic_id": "info-1",
                "figure_id": "图4-1",
                "semantic_structure": {"type": "sequence"},
                "template_id": "sequence-timeline-rounded-rect-node",
                "theme": "antv",
                "width": 460,
                "height": 377,
                "unit": "px",
                "language": "zh",
                "data": {"title": "施工阶段"},
                "evidence_ids": ["ev-1"],
                "dsl_path": "assets/diagrams/timeline.dsl",
                "renderer": {
                    "name": "@antv/infographic",
                    "version": "0.2.20",
                    "backend": "ssr",
                    "postprocessor": "foreignobject-to-text/0.1",
                },
                "svg_path": "assets/diagrams/timeline.svg",
                "status": "rendered",
            }
        ],
    )
    write_json(
        tmp_path / "data" / "coordination_issues.json",
        [
            {
                "issue_id": "ci-1",
                "type": "clash",
                "model_ids": ["model-1"],
                "element_ids": ["el-1"],
                "status": "open",
            }
        ],
    )
    return tmp_path


def test_all_schemas_are_valid_draft_2020_12() -> None:
    for name in SCHEMAS:
        jsonschema.Draft202012Validator.check_schema(load_schema(name))


def test_valid_project_passes(tmp_path) -> None:
    project = build_project(tmp_path)
    report = validate_project(project)
    assert report["valid"], report["errors"]
    assert report["errors"] == []


def test_dangling_evidence_reference(tmp_path) -> None:
    project = build_project(tmp_path)
    path = project / "data" / "requirements.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["evidence_ids"] = ["ev-missing"]
    write_json(path, data)
    report = validate_project(project)
    assert not report["valid"]
    assert any(e["code"] == "dangling_reference" for e in report["errors"])


def test_dangling_content_fact_reference(tmp_path) -> None:
    project = build_project(tmp_path)
    path = project / "data" / "content_blocks.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["fact_ids"] = ["fact-missing"]
    write_json(path, data)
    report = validate_project(project)
    assert any(e["code"] == "dangling_reference" for e in report["errors"])


def test_input_hash_mismatch(tmp_path) -> None:
    project = build_project(tmp_path)
    with (project / "input" / "tender.pdf").open("ab") as fh:
        fh.write(b"tampered")
    report = validate_project(project)
    assert any(e["code"] == "input_hash_mismatch" for e in report["errors"])


def test_schema_error_reported(tmp_path) -> None:
    project = build_project(tmp_path)
    path = project / "data" / "criteria.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["max_score"] = "10"
    write_json(path, data)
    report = validate_project(project)
    assert any(e["code"] == "registry_schema" for e in report["errors"])


def test_duplicate_ids_reported(tmp_path) -> None:
    project = build_project(tmp_path)
    path = project / "data" / "evidence.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.append(dict(data[0]))
    write_json(path, data)
    report = validate_project(project)
    assert any(e["code"] == "duplicate_id" for e in report["errors"])


def test_model_link_target_dangling(tmp_path) -> None:
    project = build_project(tmp_path)
    path = project / "data" / "model_links.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["target_id"] = "boq-missing"
    write_json(path, data)
    report = validate_project(project)
    assert any(e["code"] == "dangling_reference" for e in report["errors"])


def test_model_element_revision_dangling(tmp_path) -> None:
    project = build_project(tmp_path)
    path = project / "data" / "model_elements.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["revision_id"] = "rev-missing"
    write_json(path, data)
    report = validate_project(project)
    assert any(e["code"] == "dangling_reference" for e in report["errors"])


def test_validate_document_returns_readable_errors() -> None:
    errors = validate_document({"source_id": "x"}, "source")
    assert errors and "sha256" in " ".join(errors)


def test_missing_state(tmp_path) -> None:
    report = validate_project(tmp_path)
    assert not report["valid"]
    assert report["errors"][0]["code"] == "state_missing"


def test_infographic_evidence_dangling(tmp_path) -> None:
    project = build_project(tmp_path)
    path = project / "data" / "infographic_assets.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["evidence_ids"] = ["ev-missing"]
    write_json(path, data)
    report = validate_project(project)
    assert any(e["code"] == "dangling_reference" for e in report["errors"])


def test_conflict_source_dangling(tmp_path) -> None:
    project = build_project(tmp_path)
    path = project / "data" / "conflicts.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["source_ids"] = ["src-missing"]
    write_json(path, data)
    report = validate_project(project)
    assert any(e["code"] == "dangling_reference" for e in report["errors"])


@pytest.mark.parametrize("missing_file", [False, True])
def test_evidence_requires_registered_source(tmp_path, capsys, missing_file) -> None:
    project = build_project(tmp_path)
    path = project / "data" / "sources.json"
    if missing_file:
        path.rename(path.with_suffix(".backup"))
    else:
        write_json(path, [])
    assert main(["validate", "--project", str(project), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert not report["valid"]
    assert any(item["code"] == "dangling_reference" and
               item["path"] == "data/evidence.json[0].source_id" for item in report["errors"])


@pytest.mark.parametrize("bad", [None, [], {"req_id": "x", "evidence_ids": [{}]}])
def test_ignored_invalid_row_keeps_indices(tmp_path, bad) -> None:
    project = build_project(tmp_path)
    path = project / "data" / "requirements.json"
    valid = json.loads(path.read_text(encoding="utf-8"))[0]
    valid["evidence_ids"] = ["ev-missing"]
    write_json(path, [bad, valid])
    report = validate_project(project)
    assert not report["valid"]
    errors = {(e["code"], e["path"]) for e in report["errors"]}
    assert ("registry_schema", "data/requirements.json[0]") in errors
    assert ("dangling_reference", "data/requirements.json[1].evidence_ids") in errors
