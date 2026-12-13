"""S42 审查反例：无裁决、多材料、肯定/否定证据与部位绑定。"""

from __future__ import annotations

import pytest

from tenderblueprint.distill.compose import compose_modules, plan_composition


def _module(mid: str, topics: list[str], text: str) -> tuple[dict, dict[str, str]]:
    module = {
        "module_id": mid,
        "title": "",
        "topics": topics,
        "requires": [],
        "excludes": [],
        "parameters": [],
        "blocks": [{"id": "b01"}],
        "visual": {"blocks": ["b01"]},
        "status": "reusable",
    }
    return module, {"b01": text}


def _request(text: str, topics: list[str], conditions: list[str] | None = None) -> dict:
    return {
        "request_id": "s42-review",
        "synthetic": True,
        "mode": "both",
        "tender": {"title": "审查反例", "bid_mode": "bright"},
        "conditions": conditions or [],
        "requirements": [
            {
                "req_id": "R1",
                "text": text,
                "mandatory": True,
                "topics": topics,
            }
        ],
    }


def test_theme_match_without_applicable_decision_never_delivers() -> None:
    module, texts = _module("roof.coil", ["屋面防水", "卷材"], "屋面防水采用卷材铺贴。")
    plan = plan_composition(
        _request("地下室防水禁止采用卷材铺贴。", ["屋面防水"]),
        [module],
        {"roof.coil": texts},
    )
    row = plan["requirements"][0]
    assert row["blocks"] == []
    assert row["status"] == "mandatory_gap"
    assert plan["layers"]["content_ready"] is False


def test_multiple_prohibited_materials_all_checked() -> None:
    module, texts = _module(
        "basement.coat", ["地下室防水", "涂膜"], "地下室采用涂膜施工，检查记录齐全。"
    )
    plan = plan_composition(
        _request("地下室防水禁止采用卷材和涂膜。", ["地下室防水"]),
        [module],
        {"basement.coat": texts},
    )
    row = plan["requirements"][0]
    assert row["blocks"] == []
    assert row["status"] == "mandatory_gap"
    assert any(g["code"] == "forbidden_practice_conflict" for g in plan["gaps"])


def test_must_requirement_needs_positive_evidence() -> None:
    module, texts = _module(
        "roof.coil", ["屋面防水", "卷材"], "屋面禁止采用涂膜，应采用卷材施工。"
    )
    plan = plan_composition(
        _request("屋面防水必须采用涂膜。", ["屋面防水"]),
        [module],
        {"roof.coil": texts},
    )
    row = plan["requirements"][0]
    assert row["blocks"] == []
    assert row["status"] == "mandatory_gap"


def test_must_requirement_positive_evidence_delivers() -> None:
    module, texts = _module("roof.coat", ["屋面防水", "涂膜"], "屋面采用涂膜防水施工。")
    plan = plan_composition(
        _request("屋面防水必须采用涂膜。", ["屋面防水"]),
        [module],
        {"roof.coat": texts},
    )
    row = plan["requirements"][0]
    assert row["blocks"]
    assert row["status"] == "responded"


def test_negation_does_not_cross_part_in_same_block() -> None:
    module, texts = _module(
        "mixed",
        ["地下室防水", "屋面防水", "卷材"],
        "屋面禁止采用卷材，地下室采用卷材防水，检查记录齐全。",
    )
    plan = plan_composition(
        _request("地下室防水禁止采用卷材。", ["地下室防水"]),
        [module],
        {"mixed": texts},
    )
    row = plan["requirements"][0]
    assert row["blocks"] == []
    assert row["status"] == "mandatory_gap"


@pytest.mark.parametrize("reverse", [False, True])
def test_project_ban_survives_general_requirement(tmp_path, reverse) -> None:
    sentence = "屋面采用卷材防水施工。"
    module, texts = _module("roof", ["屋面防水"], sentence)
    req = _request("屋面防水禁止采用卷材。", ["屋面防水"])
    req["requirements"].append(dict(req["requirements"][0], req_id="R2", text="屋面防水施工方案"))
    if reverse:
        req["requirements"].reverse()
    plan = plan_composition(req, [module], {"roof": texts})
    for row in plan["requirements"]:
        assert row["blocks"] == []
        assert row["adjudication"]["blocked_module_ids"] == ["roof"]
    dest = tmp_path / "preview"
    assert compose_modules(req, [module], {"roof": texts}, dest)["ok"]
    for mode in ("document", "visual"):
        files = list((dest / "source" / mode).rglob("*.typ"))
        assert files
        assert all(sentence not in path.read_text(encoding="utf-8") for path in files)


@pytest.mark.parametrize(("requirement", "body", "ready"), [
    ("屋面防水禁止采用卷材。", "屋面检查脚手架安全，记录齐全。", False),
    ("屋面防水禁止采用卷材。", "屋面不采用涂膜改为采用卷材防水施工。", False),
    ("屋面防水必须采用卷材和涂膜。", "屋面检查卷材和涂膜库存，待定。", False),
    ("屋面防水禁止采用卷材。", "屋面不采用卷材，改用涂膜并留存检查记录。", True),
    ("屋面防水必须采用卷材和涂膜。", "屋面采用卷材防水施工。", False),
    ("屋面防水必须采用卷材或涂膜。", "屋面采用卷材防水施工。", True),
    ("屋面防水必须采用卷材或涂膜。", "屋面采用涂膜防水施工。", True),
    ("屋面防水必须采用卷材和涂膜。", "屋面采用卷材，屋面禁止采用涂膜。", False),
    ("屋面防水必须采用卷材和涂膜。", "屋面采用卷材和涂膜防水施工。", True),
])
def test_mandatory_material_coverage(requirement, body, ready) -> None:
    module, texts = _module("roof", ["屋面防水"], body)
    plan = plan_composition(_request(requirement, ["屋面防水"]), [module], {"roof": texts})
    assert plan["layers"]["content_ready"] is ready
    assert bool(plan["requirements"][0]["blocks"]) is ready


def test_must_evidence_excluded_by_requested_blocks() -> None:
    module, texts = _module("roof", ["屋面防水"], "屋面采用卷材施工。")
    module["blocks"].append({"id": "b02"})
    texts["b02"] = "屋面采用涂膜防水施工。"
    req = _request("屋面防水必须采用卷材和涂膜。", ["屋面防水"])
    req["requirements"][0]["block_ids"] = ["b01"]
    plan = plan_composition(req, [module], {"roof": texts})
    assert plan["layers"]["content_ready"] is False
