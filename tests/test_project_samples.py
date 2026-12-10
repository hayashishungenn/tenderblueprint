"""init 生成的合成登记样例测试（T18）。

样例位于 data/samples/，只作格式演示：必须可按 Schema 校验、
引用闭合，且不得被 validate 或根登记计入真实数据。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.schema import load_registry_data, validate_project
from tenderblueprint.workflow import state as state_module
from tenderblueprint.workflow.state import (
    PROJECT_SAMPLE_FILES,
    ProjectError,
    copy_project_samples,
    init_project,
)

# 样例文件 -> Schema 逻辑名（与 DATA_FILES 的对应关系一致）
SAMPLE_SCHEMAS = {
    "sources.sample.json": "source",
    "evidence.sample.json": "evidence",
    "requirements.sample.json": "requirement",
    "criteria.sample.json": "criterion",
    "boq_items.sample.json": "boq_item",
    "activities.sample.json": "activity",
    "calendars.sample.json": "calendar",
}

SAMPLE_ID_PREFIXES = (
    "src-sample-",
    "ev-sample-",
    "req-sample-",
    "crit-sample-",
    "boq-sample-",
    "act-sample-",
    "cal-sample-",
)


def _samples_dir(root: Path) -> Path:
    return root / "data" / "samples"


def _load_sample(root: Path, filename: str) -> list[dict]:
    result = load_registry_data(_samples_dir(root) / filename, SAMPLE_SCHEMAS[filename])
    assert result["status"] == "ok", result
    return result["items"]


def test_init_copies_all_samples_with_synthetic_label(tmp_path) -> None:
    init_project(tmp_path)
    samples = _samples_dir(tmp_path)
    assert samples.is_dir()
    for filename in PROJECT_SAMPLE_FILES:
        assert (samples / filename).is_file(), filename
    # 7 个 JSON + README，与模板清单一致
    assert set(SAMPLE_SCHEMAS) | {"README.md"} == set(PROJECT_SAMPLE_FILES)
    for filename in PROJECT_SAMPLE_FILES:
        text = (samples / filename).read_text(encoding="utf-8")
        assert "合成" in text, filename


def test_samples_pass_registry_schema(tmp_path) -> None:
    init_project(tmp_path)
    for filename, schema_name in SAMPLE_SCHEMAS.items():
        result = load_registry_data(_samples_dir(tmp_path) / filename, schema_name)
        assert result["status"] == "ok", filename
        assert result["items"], filename


def test_sample_references_are_closed(tmp_path) -> None:
    init_project(tmp_path)
    sources = _load_sample(tmp_path, "sources.sample.json")
    evidence = _load_sample(tmp_path, "evidence.sample.json")
    requirements = _load_sample(tmp_path, "requirements.sample.json")
    criteria = _load_sample(tmp_path, "criteria.sample.json")
    boq_items = _load_sample(tmp_path, "boq_items.sample.json")
    activities = _load_sample(tmp_path, "activities.sample.json")
    calendars = _load_sample(tmp_path, "calendars.sample.json")

    source_ids = {item["source_id"] for item in sources}
    evidence_ids = {item["evidence_id"] for item in evidence}
    requirement_ids = {item["req_id"] for item in requirements}
    criterion_ids = {item["criterion_id"] for item in criteria}
    boq_ids = {item["item_id"] for item in boq_items}
    activity_ids = {item["id"] for item in activities}
    calendar_ids = {item["calendar_id"] for item in calendars}

    assert source_ids == {"src-sample-001"}
    for item in evidence:
        assert item["source_id"] in source_ids
    for item in requirements:
        assert item["evidence_ids"]
        assert set(item["evidence_ids"]) <= evidence_ids
    for item in criteria:
        assert item["evidence_ids"]
        assert set(item["evidence_ids"]) <= evidence_ids
    for item in boq_items:
        if item.get("source_id"):
            assert item["source_id"] in source_ids
    predecessor_targets: set[str] = set()
    predecessor_types: set[str] = set()
    for item in activities:
        if item.get("calendar_id"):
            assert item["calendar_id"] in calendar_ids
        for pred in item.get("predecessors") or []:
            assert pred["id"] in activity_ids
            predecessor_targets.add(pred["id"])
            predecessor_types.add(pred.get("type"))
    assert {"FS", "SS"} <= predecessor_types
    assert predecessor_targets <= activity_ids
    assert requirement_ids and criterion_ids and boq_ids

    # ID 前缀统一为合成前缀
    all_ids = (
        source_ids
        | evidence_ids
        | requirement_ids
        | criterion_ids
        | boq_ids
        | activity_ids
        | calendar_ids
    )
    for value in all_ids:
        assert value.startswith(SAMPLE_ID_PREFIXES), value


def test_sample_boq_units_and_calendar_holiday(tmp_path) -> None:
    init_project(tmp_path)
    units = json.loads((tmp_path / "data" / "units.json").read_text(encoding="utf-8"))
    symbols = {u["symbol"] for u in units}
    for item in _load_sample(tmp_path, "boq_items.sample.json"):
        assert item["unit"] in symbols

    calendars = _load_sample(tmp_path, "calendars.sample.json")
    assert calendars[0]["workweek"] == [1, 2, 3, 4, 5]
    assert calendars[0]["holidays"]
    assert calendars[0]["holidays"][0]["date"] == "2026-01-01"


def test_samples_not_counted_as_registry_data(tmp_path) -> None:
    init_project(tmp_path)
    # 根登记仍为空（units.json 为默认单位表），样例未写入根目录
    for filename in (
        "sources.json",
        "evidence.json",
        "requirements.json",
        "criteria.json",
        "boq_items.json",
        "activities.json",
        "calendars.json",
    ):
        root_file = tmp_path / "data" / filename
        assert json.loads(root_file.read_text(encoding="utf-8")) == [], filename
    units = json.loads((tmp_path / "data" / "units.json").read_text(encoding="utf-8"))
    assert any(u["symbol"] == "m" for u in units)

    report = validate_project(tmp_path)
    assert report["valid"], report["errors"]
    assert report["errors"] == []


def test_missing_samples_template_raises_and_writes_nothing(tmp_path, monkeypatch) -> None:
    fake_templates = tmp_path / "missing-templates"
    fake_templates.mkdir()
    project = tmp_path / "proj"
    monkeypatch.setattr(
        state_module,
        "resource_root",
        lambda name: fake_templates,
    )
    with pytest.raises(ProjectError) as exc:
        init_project(project)
    assert exc.value.code == "samples_missing"
    # 不写半套样例，也不留半成品项目状态
    assert not (project / "data" / "samples").exists()
    assert not list(project.rglob("*.sample.json")) if project.exists() else True
    assert not (project / "project-state.json").exists()


def test_missing_samples_via_resources_monkeypatch(tmp_path, monkeypatch) -> None:
    import tenderblueprint.resources as resources_module

    fake_templates = tmp_path / "missing-templates-2"
    fake_templates.mkdir()
    project = tmp_path / "proj2"
    monkeypatch.setattr(
        resources_module,
        "resource_root",
        lambda name: fake_templates,
    )
    with pytest.raises(ProjectError) as exc:
        init_project(project)
    assert exc.value.code == "samples_missing"
    assert not (project / "data" / "samples").exists()


def test_copy_helper_does_not_overwrite_existing(tmp_path) -> None:
    init_project(tmp_path)
    samples = _samples_dir(tmp_path)
    target = samples / "sources.sample.json"
    marker = '[{"source_id": "用户已修改"}]\n'
    target.write_text(marker, encoding="utf-8")

    written = copy_project_samples(tmp_path)
    assert written == []
    assert target.read_text(encoding="utf-8") == marker

    # 对全新根目录重复调用 helper 同样不覆盖
    fresh = tmp_path / "fresh"
    first = copy_project_samples(fresh)
    assert {p.name for p in first} == set(PROJECT_SAMPLE_FILES)
    readme = fresh / "data" / "samples" / "README.md"
    readme.write_text("用户自定义 README\n", encoding="utf-8")
    second = copy_project_samples(fresh)
    assert second == []
    assert readme.read_text(encoding="utf-8") == "用户自定义 README\n"
