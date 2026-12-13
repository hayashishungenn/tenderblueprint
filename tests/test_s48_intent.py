"""S48 一句话调用解析与入口路由测试（合成文本）。"""

from tenderblueprint.skill.intent import diff_against_hard_constraints, parse_intent, route_intent


def test_example_sentence_parses_all_fields():
    intent = parse_intent(
        "按本次招标文件、清单和图纸做江苏项目的 A4 技术标，沿用本机屋面防水做法，同时给我一套图册。"
    )
    assert intent["location"] == "江苏"
    assert intent["route"] == "whole_bid"
    assert intent["requested_route"] == "whole_bid"
    assert intent["inputs"] == ["招标文件", "工程量清单", "图纸"]
    assert intent["tender_provided"] is True
    assert intent["output_modes"] == ["document", "visual"]
    assert intent["focus"] == ["屋面防水"]
    assert intent["private_permission"] == "allowed"
    assert intent["private_scope"] == ["屋面防水"]
    assert intent["pseudo_requirements_generated"] is False
    assert intent["tender_requirements"] == []
    routing = route_intent(intent)
    assert routing["route"] == "whole_bid"
    assert routing["output_modes"] == ["document", "visual"]
    assert routing["formal_ready"] is False
    assert routing["default_draft"] is True


def test_pure_template_without_tender_generates_no_requirements():
    intent = parse_intent("只要一个纯模板")
    assert intent["route"] == "pure_template"
    assert intent["tender_provided"] is False
    assert intent["missing_inputs"] == []
    assert intent["tender_requirements"] == []
    assert intent["pseudo_requirements_generated"] is False
    assert route_intent(intent)["template_usable_without_tender"] is True


def test_whole_without_tender_is_missing_inputs_draft():
    intent = parse_intent("做一份江苏住宅项目的技术标")
    assert intent["requested_route"] == "whole_bid"
    assert intent["route"] == "missing_inputs_draft"
    assert intent["location"] == "江苏"
    assert intent["project"]["building_type"] == "住宅"
    assert "招标文件" in intent["missing_inputs"]
    assert intent["tender_requirements"] == []
    assert any("缺失输入" in item for item in intent["must_confirm"])


def test_single_review_export_modify_routes():
    assert parse_intent("按招标文件只做屋面防水专项方案")["route"] == "single_plan"
    assert parse_intent("帮我审核这份技术标并模拟评标")["route"] == "review"
    assert parse_intent("正式导出并交付发布")["route"] == "export"
    modify = parse_intent("在原稿上改第三章，接着做")
    assert modify["route"] == "modify_continue"


def test_locations_page_limit_and_modes():
    sh = parse_intent("上海厂房项目，按招标文件做图册，篇幅不超过60页")
    assert sh["location"] == "上海"
    assert sh["project"]["building_type"] == "厂房"
    assert sh["page_limit"] == 60
    assert sh["output_modes"] == ["visual"]
    zj = parse_intent("浙江住宅项目约50页技术标")
    assert zj["location"] == "浙江"
    assert zj["target_pages"] == 50
    assert zj["page_limit"] is None


def test_private_permission_denied_and_unknown():
    assert parse_intent("做技术标，不要用本机历史标书")["private_permission"] == "denied"
    intent = parse_intent("按招标文件做技术标")
    assert intent["private_permission"] == "unknown"
    assert intent["private_scope"] == []


def test_hard_constraint_conflicts_hard_wins():
    hard = {"forbidden_materials": ["防水卷材"], "max_pages": 100}
    intent = parse_intent("按招标文件做屋面防水，用防水卷材，篇幅不超过200页", hard)
    diffs = diff_against_hard_constraints(intent, hard)
    kinds = {d["kind"] for d in diffs}
    assert kinds == {"forbidden_material", "page_limit_exceeded"}
    assert all(d["resolution"] == "hard_constraint_wins" for d in diffs)
    assert intent["conflicts"] == diffs


def test_low_load_defaults_and_demo_flag():
    intent = parse_intent("演示入口样例项目，做A4技术标")
    assert intent["demo"] is True
    assert intent["external_upload"] is False
    assert intent["load_local_model"] is False
    assert intent["use_ocr"] is False


def test_export_without_authorization_must_confirm():
    intent = parse_intent("正式导出交付")
    assert intent["route"] == "export"
    assert intent["formal_authorization"] is False
    assert any("授权与签认" in item for item in intent["must_confirm"])
