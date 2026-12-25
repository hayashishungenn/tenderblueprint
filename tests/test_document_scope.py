from importlib.util import find_spec

import pytest

from tenderblueprint.cli import build_parser
from tenderblueprint.skill.intent import parse_intent, route_intent


def test_bid_runtime_has_no_professional_calculators():
    for name in ("engineering.calc", "engineering.materials", "standards.catalog_full", "standards.taxonomy"):
        assert find_spec(f"tenderblueprint.{name}") is None
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["calc", "--list"])
    assert exc.value.code == 2


@pytest.mark.parametrize("command", ["build", "review", "style-import", "export"])
def test_document_only_commands(command):
    args = [command, "--project", "demo"]
    if command == "style-import":
        args.extend(["--source", "style"])
    parser = build_parser()
    if command != "export":
        assert parser.parse_args(args + ["--mode", "document"]).mode == "document"
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(args + (["--include-visual"] if command == "export" else ["--mode", "visual"]))
    assert exc.value.code == 2


def test_a4_template_keeps_body_graphics():
    route = route_intent(parse_intent("只要模板，A4 文字版，保留施工插图和表格"))
    assert route["output_modes"] == ["document"]
    assert "content_and_figures" in route["steps"]
    assert "references/authoring/typst-document.md" in route["references"]
    assert not any("typst-visual" in ref for ref in route["references"])


def test_album_negation_and_mandatory_album_are_distinct():
    text = "按招标文件做文字版，不做那个16:9的图文版"
    route = route_intent(parse_intent(text))
    assert route["output_modes"] == ["document"]
    assert route["unsupported_modes"] == []
    required = parse_intent(text, {"required_modes": ["document", "visual"]})
    assert "unsupported_delivery_mode" in {item["kind"] for item in required["conflicts"]}
    assert any("图册" in item for item in required["must_confirm"])
