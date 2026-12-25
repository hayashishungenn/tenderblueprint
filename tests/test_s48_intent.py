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
    assert routing["output_modes"] == ["document"]
    assert routing["unsupported_modes"] == ["visual"]
    assert any("图册" in item for item in routing["must_confirm"])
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
    assert route_intent(sh)["steps"] == []
    assert route_intent(sh)["output_modes"] == []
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


def test_explicit_negation_wins_over_mentions():
    intent = parse_intent("江苏项目没有招标文件，禁止使用本机历史标书，先做技术标")
    assert intent["route"] == "missing_inputs_draft"
    assert not intent["tender_provided"]
    assert intent["private_permission"] == "denied"
    assert intent["must_confirm"]
    assert parse_intent("江苏招标文件尚未上传，清单已上传")["inputs"] == ["工程量清单"]
    assert parse_intent("江苏项目有历史标书")["private_permission"] == "unknown"
    assert parse_intent("使用本机历史标书？")["private_permission"] == "unknown"
    assert parse_intent("招标文件中缺少图纸")["inputs"] == ["招标文件"]
    denied = parse_intent("使用本机历史标书", {"private_allowed": False})
    assert denied["private_permission"] == "denied" and denied["conflicts"]
    for text in ("未授权正式导出", "签认完成，正式导出", "是否授权正式导出？",
                 "已授权正式导出，现禁止导出", "没有正式授权导出"):
        result = parse_intent("江苏项目" + text)
        assert not result["formal_authorization"]
        assert result["must_confirm"]
    assert parse_intent("江苏项目已授权正式导出")["formal_authorization"]


def test_prohibition_and_pending_authorization_are_not_permission():
    for text in ("请勿使用本机历史标书", "别用历史标书"):
        assert parse_intent("江苏项目" + text)["private_permission"] == "denied"
    for text in ("尚无授权正式导出", "请勿授权正式导出", "待甲方授权正式导出"):
        result = parse_intent("江苏项目" + text)
        assert not result["formal_authorization"]
        assert result["must_confirm"]


def test_s64_single_task_routes_exempt_tender():
    # 只查标准：指向对应手册，免招标文件，仅提示条件。
    std = parse_intent("只查国家标准与图集")
    assert std["route"] == "standards_query"
    assert std["missing_inputs"] == []
    assert route_intent(std)["references"] == ["references/engineering/standards-index.md"]
    for text in ("只做脚手架安全验算", "使用本机 Python 计算钢筋用量", "结构计算", "电气计算"):
        intent = parse_intent(text)
        assert intent["route"] == "missing_inputs_draft"
        assert intent["missing_inputs"] == ["招标文件"]
        assert not any("engineering-calculations" in ref for ref in route_intent(intent)["references"])
    rebar = parse_intent("使用本机 Python 计算钢筋用量")
    assert rebar["private_permission"] == "unknown"


def test_s64_private_permission_objects_and_conditions():
    # 本机工具不算私有资料授权；条件句待确认；限定范围只放行对应对象。
    assert parse_intent("请用本机 Typst 排版已有底稿")["private_permission"] == "unknown"
    assert parse_intent("如果可以，使用历史标书")["private_permission"] == "unknown"
    mixed = parse_intent(
        "做一份技术标，明确允许复用本机屋面防水历史标书，但不要使用其他专业的历史标书"
    )
    assert mixed["private_permission"] == "allowed"
    assert mixed["private_scope"] == ["屋面防水"]
    assert parse_intent("禁止使用历史标书")["private_permission"] == "denied"


def test_s64_formal_authorization_hypothetical_and_revoked():
    assert parse_intent("假设我授权正式导出")["formal_authorization"] is False
    assert parse_intent("是否授权正式导出?")["formal_authorization"] is False
    assert parse_intent("已撤销正式导出授权")["formal_authorization"] is False
    assert parse_intent("明确授权正式导出")["formal_authorization"] is True
