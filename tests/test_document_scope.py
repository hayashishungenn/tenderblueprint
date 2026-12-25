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


@pytest.mark.parametrize("module", [
    "typesetting.visual", "typesetting.album", "distill.album",
    "interchange.visual_pptx", "interchange.pptx_native", "ingest.visual_profile",
])
def test_retired_modules_absent(module):
    assert find_spec("tenderblueprint." + module) is None


@pytest.mark.parametrize("mode", ["visual", "both"])
def test_unsupported_output_is_rejected_before_writing(tmp_path, mode):
    from tenderblueprint.quality.export import ExportError, export_project
    from tenderblueprint.typesetting.delivery import effective_modes

    with pytest.raises(ValueError):
        effective_modes(mode)
    with pytest.raises(ExportError, match="document"):
        export_project(tmp_path, delivery_mode=mode, draft=True)
    assert not list(tmp_path.iterdir())


def test_draft_rejects_non_a4_second_page(tmp_path):
    from pypdf import PdfWriter
    from tenderblueprint.quality.export import ExportError, export_project
    from tenderblueprint.workflow.state import init_project

    init_project(tmp_path, name="纸张检查")
    path = tmp_path / "build/document/main.pdf"
    path.parent.mkdir(exist_ok=True, parents=True)
    pdf = PdfWriter()
    pdf.add_blank_page(width=595, height=842)
    pdf.add_blank_page(width=960, height=540)
    pdf.write(path)
    with pytest.raises(ExportError) as error:
        export_project(tmp_path, draft=True)
    assert error.value.code == "paper_invalid"
    assert error.value.details["pages"] == [2]
    assert not list((tmp_path / "deliverables").rglob("*.pdf"))
