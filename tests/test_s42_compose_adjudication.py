"""S42 组稿裁决与草稿隔离测试。

覆盖禁用做法、部位/材料裁决、必填待核、人工复核、旧报告迁移与
草稿工作区隔离。全部合成数据。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.distill.compose import (
    ComposeError,
    compose_modules,
    load_coverage_report,
    plan_composition,
)


def _module(
    mid: str,
    topics: list[str],
    texts: dict[str, str],
    *,
    requires: list[str] | None = None,
    parameters: list[dict] | None = None,
    **extra,
) -> tuple[dict, dict[str, str]]:
    module = {
        "module_id": mid,
        "title": extra.pop("title", ""),
        "topics": topics,
        "requires": requires or [],
        "excludes": extra.pop("excludes", []),
        "parameters": parameters or [],
        "blocks": [{"id": bid} for bid in texts],
        "visual": {"blocks": list(texts)},
        "status": extra.pop("status", "reusable"),
        **extra,
    }
    return module, texts


def _request(requirements: list[dict], conditions: list[str], **extra) -> dict:
    req = {
        "request_id": "s42-adjudication",
        "synthetic": True,
        "mode": "both",
        "tender": {"title": "合成裁决测试", "bid_mode": "bright"},
        "conditions": conditions,
        "requirements": requirements,
        "parameters": extra.pop("parameters", {}),
        **extra,
    }
    return req


def _typ_blob(root: Path, sub: str) -> str:
    folder = root / sub
    if not folder.is_dir():
        return ""
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(folder.rglob("*.typ")))


def test_forbidden_practice_is_excluded_and_recorded(tmp_path) -> None:
    coil, coil_texts = _module(
        "roof.coil",
        ["屋面防水", "卷材"],
        {"b01": "屋面防水层采用SBS改性沥青卷材铺贴，搭接宽度按设计。"},
        requires=["涉及屋面防水"],
    )
    req = _request(
        [
            {
                "req_id": "R-COIL",
                "text": "屋面防水禁止采用卷材铺贴。",
                "mandatory": True,
                "topics": ["屋面防水"],
            }
        ],
        ["涉及屋面防水"],
    )
    plan = plan_composition(req, [coil], {"roof.coil": coil_texts})
    row = plan["requirements"][0]
    assert row["status"] == "mandatory_gap"
    assert row["blocks"] == []
    assert row["adjudication"]["status"] == "forbidden"
    assert plan["conflicts"] and plan["conflicts"][0]["module_id"] == "roof.coil"
    assert plan["conflicts"][0]["resolved"] is False
    assert any(g["code"] == "forbidden_practice_conflict" for g in plan["gaps"])
    assert plan["layers"]["content_ready"] is False
    assert plan["layers"]["release_ready"] is False

    result = compose_modules(req, [coil], {"roof.coil": coil_texts}, tmp_path / "out")
    assert result["ok"]
    doc = _typ_blob(tmp_path / "out/source/document", "chapters")
    vis = _typ_blob(tmp_path / "out/source/visual", "pages")
    assert "SBS改性沥青卷材铺贴" not in doc
    assert "SBS改性沥青卷材铺贴" not in vis
    conflicts = json.loads(
        (tmp_path / "out/internal/conflicts.json").read_text(encoding="utf-8")
    )
    assert conflicts["unresolved"] == 1


def test_roof_forbidden_basement_allowed_only_basement_matched(tmp_path) -> None:
    roof, roof_texts = _module(
        "roof.coil",
        ["屋面防水", "卷材"],
        {"b01": "屋面防水采用卷材铺贴。"},
        requires=["涉及屋面防水"],
    )
    basement, basement_texts = _module(
        "basement.coil",
        ["地下室防水", "卷材"],
        {"b01": "地下室防水采用卷材铺贴，基层验收合格并留存检查记录。"},
        requires=["涉及地下室防水"],
    )
    req = _request(
        [
            {
                "req_id": "R-PART",
                "text": "屋面防水禁止采用卷材铺贴，地下室防水可采用卷材铺贴。",
                "mandatory": True,
                "topics": ["屋面防水", "地下室防水"],
            }
        ],
        ["涉及屋面防水", "涉及地下室防水"],
    )
    plan = plan_composition(
        req,
        [roof, basement],
        {"roof.coil": roof_texts, "basement.coil": basement_texts},
    )
    row = plan["requirements"][0]
    assert row["matched_modules"] == ["roof.coil", "basement.coil"]
    assert row["blocks"] and all(b["module_id"] == "basement.coil" for b in row["blocks"])
    statuses = {a["module_id"]: a["status"] for a in plan["adjudications"]}
    assert statuses == {"roof.coil": "forbidden", "basement.coil": "allowed"}
    assert plan["conflicts"][0]["resolved"] is True
    assert row["status"] in ("responded", "mandatory_partial")
    assert any(
        "地下室" in b["snippet"] for b in row["blocks"]
    )

    result = compose_modules(
        req,
        [roof, basement],
        {"roof.coil": roof_texts, "basement.coil": basement_texts},
        tmp_path / "out",
    )
    doc = _typ_blob(tmp_path / "out/source/document", "chapters")
    assert "地下室防水采用卷材铺贴" in doc
    assert "屋面防水采用卷材铺贴。" not in doc


def _parameter(key: str, label: str, *, required: bool = True) -> dict:
    return {
        "key": key,
        "label": label,
        "type": "text",
        "required": required,
        "source": "drawing",
        "missing": "pending",
    }


def _parameter_module() -> tuple[dict, dict[str, str]]:
    return _module(
        "roof.paint",
        ["屋面防水", "涂膜"],
        {"b01": "屋面涂膜防水施工，面积{{area}}平方米，厚度{{thickness}}毫米，检查记录留存。"},
        requires=["涉及屋面防水"],
        parameters=[
            _parameter("area", "施工面积"),
            _parameter("thickness", "涂膜厚度"),
        ],
    )


def test_required_pending_blocks_content_ready_until_bound() -> None:
    module, texts = _parameter_module()
    req = _request(
        [
            {
                "req_id": "R-PAINT",
                "text": "屋面涂膜防水施工与检查记录。",
                "mandatory": True,
                "topics": ["屋面防水"],
            }
        ],
        ["涉及屋面防水"],
    )
    first = plan_composition(req, [module], {"roof.paint": texts})
    assert first["summary"]["required_pending_parameters"] == 2
    assert first["complete"] is False
    assert first["blocked"] is True
    assert first["layers"] == {
        "structural_coverage": True,
        "content_ready": False,
        "release_ready": False,
    }
    assert len(first["requirements"][0]["blocks"]) == 1

    req["parameters"] = {"area": "120"}
    second = plan_composition(req, [module], {"roof.paint": texts})
    assert second["summary"]["required_pending_parameters"] == 1
    assert second["complete"] is False
    assert second["pending"][0]["key"] == "thickness"
    assert second["pending"][0]["affected_req_ids"] == ["R-PAINT"]
    assert second["project_blockers"] == []

    req["parameters"] = {"area": "120", "thickness": "2.0"}
    third = plan_composition(req, [module], {"roof.paint": texts})
    assert third["summary"]["required_pending_parameters"] == 0
    assert third["complete"] is True
    assert third["layers"]["content_ready"] is True


def test_optional_pending_is_hint_only() -> None:
    module, texts = _module(
        "roof.optional",
        ["屋面防水"],
        {"b01": "屋面防水施工，备注{{note}}，检查记录留存。"},
        requires=["涉及屋面防水"],
        parameters=[_parameter("note", "备注", required=False)],
    )
    req = _request(
        [{"req_id": "R-OPT", "text": "屋面防水施工与检查记录。", "mandatory": True, "topics": ["屋面防水"]}],
        ["涉及屋面防水"],
    )
    plan = plan_composition(req, [module], {"roof.optional": texts})
    assert plan["summary"]["pending_parameters"] == 1
    assert plan["summary"]["required_pending_parameters"] == 0
    assert plan["complete"] is True


def test_manual_review_for_double_negation_never_delivers() -> None:
    module, texts = _module(
        "roof.coil",
        ["屋面防水", "卷材"],
        {"b01": "屋面防水采用卷材铺贴。"},
        requires=["涉及屋面防水"],
    )
    req = _request(
        [
            {
                "req_id": "R-MANUAL",
                "text": "屋面不得不采用卷材铺贴。",
                "mandatory": True,
                "topics": ["屋面防水"],
            }
        ],
        ["涉及屋面防水"],
    )
    plan = plan_composition(req, [module], {"roof.coil": texts})
    row = plan["requirements"][0]
    assert row["status"] == "mandatory_gap"
    assert row["adjudication"]["manual_review"] is True
    assert any(g["code"] == "manual_review_required" for g in plan["gaps"])
    assert plan["blocked"] is True


def test_duplicate_requirement_id_is_rejected() -> None:
    module, texts = _module(
        "roof.ok", ["屋面防水"], {"b01": "屋面涂膜防水施工与检查记录。"}, requires=["涉及屋面防水"]
    )
    req = _request(
        [
            {"req_id": "R1", "text": "屋面防水施工。", "topics": ["屋面防水"]},
            {"req_id": "R1", "text": "另一个要求。", "topics": ["屋面防水"]},
        ],
        ["涉及屋面防水"],
    )
    with pytest.raises(ComposeError) as exc:
        plan_composition(req, [module], {"roof.ok": texts})
    assert exc.value.code == "request_invalid"


def test_draft_modules_require_explicit_draft_workspace() -> None:
    module, texts = _module(
        "draft.roof",
        ["屋面防水"],
        {"method": "屋面涂膜防水施工。", "checks": "项目核对 {{zone}}。"},
        requires=["涉及屋面防水"],
        parameters=[_parameter("zone", "作业区域")],
        draft_only=True,
        allow_auto_insert=False,
        review_status="pending_review",
        review={"status": "unreviewed", "draft_material_only": True},
    )
    req = _request(
        [{"req_id": "R1", "text": "屋面防水施工。", "mandatory": True, "topics": ["屋面防水"]}],
        ["涉及屋面防水"],
    )
    with pytest.raises(ComposeError) as exc:
        plan_composition(req, [module], {"draft.roof": texts})
    assert exc.value.code == "draft_source_rejected"

    req["draft_workspace"] = True
    plan = plan_composition(req, [module], {"draft.roof": texts})
    assert plan["draft"]["draft_only"] is True
    assert plan["draft"]["formal_manifest"] is False
    assert plan["layers"]["release_ready"] is False


def test_ineligible_draft_is_rejected_even_in_draft_workspace() -> None:
    module, texts = _module(
        "draft.bad",
        ["屋面防水"],
        {"method": "屋面涂膜防水施工。", "checks": "项目核对 {{zone}}。"},
        requires=["涉及屋面防水"],
        draft_only=True,
        allow_auto_insert=True,
        review_status="pending_review",
    )
    req = _request(
        [{"req_id": "R1", "text": "屋面防水施工。", "topics": ["屋面防水"]}],
        ["涉及屋面防水"],
        draft_workspace=True,
    )
    with pytest.raises(ComposeError) as exc:
        plan_composition(req, [module], {"draft.bad": texts})
    assert exc.value.code == "draft_eligibility_failed"


def test_old_coverage_report_is_marked_needs_migration(tmp_path) -> None:
    old = {
        "format": "tenderblueprint-composition-coverage",
        "format_version": "1.0",
        "requirements": [],
        "complete": True,
    }
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps(old), encoding="utf-8")
    loaded = load_coverage_report(path)
    assert loaded["needs_migration"] is True
    assert "layers" in loaded["migration_missing"]
    assert loaded["complete"] is True  # 旧值保留，读取方不得当作 1.1 完整。
