"""S42 五组草稿口径回归：任一组必填未绑定都不得判完整。"""

from __future__ import annotations

from tenderblueprint.distill.compose import plan_composition

GROUPS = ("土建", "机电", "装饰", "组织管理", "质量与季节措施")


def _group_modules(group: str) -> tuple[list[dict], dict[str, dict[str, str]]]:
    modules, texts = [], {}
    for index in (1, 2):
        mid = f"draft-{group}-{index}"
        texts[mid] = {
            "method": f"{group}第{index}段施工做法，分区明确，检查记录留存。",
            "checks": f"项目核对 {{{{zone}}}} 与 {{{{thickness}}}}。",
        }
        modules.append(
            {
                "module_id": mid,
                "title": f"{group}第{index}段",
                "topics": [group, f"{group}第{index}段"],
                "requires": [],
                "excludes": [],
                "parameters": [
                    {"key": "zone", "label": "作业区域", "type": "text", "required": True, "missing": "pending"},
                    {"key": "thickness", "label": "厚度", "type": "text", "required": True, "missing": "pending"},
                ],
                "blocks": [{"id": "method"}, {"id": "checks"}],
                "visual": {"blocks": ["method", "checks"]},
                "status": "reusable",
            }
        )
    return modules, texts


def test_five_groups_never_content_ready_with_required_pending() -> None:
    for group in GROUPS:
        modules, texts = _group_modules(group)
        request = {
            "request_id": f"s42-{group}",
            "synthetic": True,
            "mode": "both",
            "tender": {"title": f"{group}合成组稿", "bid_mode": "bright"},
            "conditions": [],
            "requirements": [
                {
                    "req_id": f"R-{group}",
                    "text": f"{group}施工做法与检查记录。",
                    "mandatory": True,
                    "module_ids": [m["module_id"] for m in modules],
                    "topics": [group],
                }
            ],
        }
        plan = plan_composition(request, modules, texts)
        assert plan["summary"]["requirements"] == 1
        assert len(plan["selected"]) == 2
        assert len(plan["requirements"][0]["blocks"]) >= 2
        assert plan["summary"]["required_pending_parameters"] >= 2
        assert plan["layers"]["content_ready"] is False
        assert plan["layers"]["release_ready"] is False
        assert plan["complete"] is False
        assert plan["blocked"] is True
        for mid in plan["selected"]:
            assert any(str(text).strip() for text in texts[mid].values())
