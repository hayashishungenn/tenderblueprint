"""S47 排版侧：同一绑定计划、六组模式、九页型、目录/长表/页限与交付清单。"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.typesetting.album import render_main_typ, render_page_typ
from tenderblueprint.typesetting.delivery import (
    NINE_PAGE_KINDS,
    assert_same_binding,
    build_check_album_pages,
    build_delivery_manifest,
    build_visual_pages,
    check_build_binding,
    content_sha256,
    effective_modes,
    paginate_toc,
    paper_size,
    prune_for_page_limit,
    split_long_text,
    validate_bound_plan,
    validate_delivery_manifest,
    validate_fonts,
    wrap_heading_first_paragraph,
)

REPO = Path(__file__).resolve().parents[1]
needs_typst = pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sample_plan(**overrides) -> dict:
    plan = {
        "title": "合成项目技术标",
        "basis_version": "req-v1",
        "bid_mode": "bright",
        "paper": "16:9",
        "parameters": {"工期": "30日"},
        "chapters": [
            {
                "chapter_id": "ch1",
                "title": "施工部署",
                "render_blocks": [
                    {"qualified_id": "M1/B1", "block_id": "B1", "req_id": "R1", "text": "先施工后装饰，雨季不得在低于5度时作业。"},
                    {"qualified_id": "M1/B2", "block_id": "B2", "req_id": "R1", "text": "材料进场须复检，合格后方可使用。"},
                ],
            },
            {
                "chapter_id": "ch2",
                "title": "质量措施",
                "render_blocks": [
                    {"qualified_id": "M2/B1", "block_id": "B1", "req_id": "R2", "text": "每道工序执行三检制。"},
                ],
            },
        ],
        "figures": [
            {
                "figure_id": "F1", "number": "图3-1", "kind": "drawing",
                "block_id": "M1/B1", "caption": "节点图", "asset": "assets/node.png",
                "basis_version": "req-v1",
            }
        ],
        "steps": ["放线", "安装", "调试"],
        "step_ids": ["s1", "s2", "s3"],
        "relations": [
            {"from": "s1", "to": "s2"},
            {"from": "s2", "to": "s3"},
        ],
        "schedule": [
            {"label": "放线", "start": 0, "duration": 3},
            {"label": "安装", "start": 3, "duration": 5},
        ],
        "total_days": 30,
        "materials": [["泵", "DN100", "2台", "清单B-01"]],
        "defects": [
            {"title": "空鼓", "defect": "瓷砖空鼓", "cause": "基层不洁", "correction": "铲除重贴", "prevention": "基层验收"}
        ],
        "comparisons": [
            {"title": "两窗口对比", "left_title": "左", "left_body": "甲做法", "right_title": "右", "right_body": "乙做法"}
        ],
        "site_plan": {"title": "总平面", "asset": "", "missing": ["总平面图（授权原图）"], "legend": ["办公室"]},
    }
    plan.update(overrides)
    return plan


@pytest.mark.parametrize("mode", ["document", "visual", "both"])
@pytest.mark.parametrize("bid_mode", ["bright", "anonymous"])
def test_six_group_mode_bid_matrix(mode, bid_mode) -> None:
    entries = [
        {"kind": kind, "source_entry": f"build/{kind}/main.pdf", "output": f"{kind}.pdf", "sha256": sha(kind), "pages": 3}
        for kind in effective_modes(mode)
    ]
    manifest = build_delivery_manifest(
        mode=mode, bid_mode=bid_mode, entries=entries,
        page_indexes={kind: [1, 2, 3] for kind in effective_modes(mode)},
    )
    result = validate_delivery_manifest(manifest, expected_mode=mode, expected_entries=entries)
    assert result["ok"], result["errors"]
    assert manifest["effective_modes"] == list(effective_modes(mode))


def test_both_to_visual_residual_and_missing() -> None:
    entries = [
        {"kind": "document", "output": "d.pdf", "sha256": sha("d"), "pages": 2},
        {"kind": "visual", "output": "v.pdf", "sha256": sha("v"), "pages": 2},
    ]
    manifest = build_delivery_manifest(mode="both", bid_mode="bright", entries=entries)
    residual = validate_delivery_manifest(manifest, expected_mode="visual")
    codes = {e["code"] for e in residual["errors"]}
    assert "delivery_residual_mode" in codes and "delivery_mode_mismatch" in codes
    visual_only = build_delivery_manifest(mode="visual", bid_mode="bright", entries=entries[:1])
    missing = validate_delivery_manifest(visual_only, expected_mode="both")
    # 清单模式为 visual 但条目只有 document：既缺有效 visual 条目，也属模式不符。
    assert {e["code"] for e in missing["errors"]} >= {"delivery_entry_missing", "delivery_mode_mismatch"}


def test_delivery_manifest_sha_pages_and_index_bounds() -> None:
    entry = {"kind": "visual", "output": "v.pdf", "sha256": sha("v"), "pages": 2}
    manifest = build_delivery_manifest(
        mode="visual", bid_mode="bright", entries=[entry], page_indexes={"visual": [1, 99]}
    )
    bad = dict(entry, sha256="0" * 64, pages=9)
    result = validate_delivery_manifest(manifest, expected_mode="visual", expected_entries=[bad])
    codes = {e["code"] for e in result["errors"]}
    assert {"delivery_sha_mismatch", "delivery_pages_mismatch", "delivery_page_index_out_of_range"} <= codes


def test_same_binding_and_check_album_from_plan_only() -> None:
    plan = sample_plan()
    blocks = [b for c in plan["chapters"] for b in c["render_blocks"]]
    pages = build_visual_pages(plan)
    assert assert_same_binding(plan, document_blocks=blocks, visual_pages=pages, checklist_pages=build_check_album_pages(plan))["ok"]
    # 检查表只取计划正文：外部“原卡”变化不影响已绑定页（无重读原卡分支）。
    external_cards = {"施工部署": {"body": "原卡旧文不应入稿"}}
    check_pages = build_check_album_pages(plan)
    texts = [item for page in check_pages for item in page["items"]]
    assert not any("原卡旧文" in text for text in texts)
    assert texts == [b["text"] for b in blocks]
    drifted_pages = [p for p in pages if "M1/B1" not in (p.get("block_ids") or [])]
    drifted = assert_same_binding(plan, visual_pages=drifted_pages)
    assert not drifted["ok"]


def test_figure_boundaries_stale_duplicate_wide_identity_dimension() -> None:
    plan = sample_plan(
        bid_mode="anonymous", tenderer="张三合成名",
        figures=[
            {"figure_id": "F1", "number": "图3-1", "kind": "drawing", "block_id": "M1/B1", "caption": "节点", "asset": "a.png", "basis_version": "req-v0"},
            {"figure_id": "F2", "number": "图3-1", "kind": "drawing", "block_id": "M1/B1", "caption": "节点二", "asset": "b.png", "basis_version": "req-v1", "width_pct": 130},
            {"figure_id": "F3", "number": "图3-2", "kind": "drawing", "block_id": "M9/ZZ", "caption": "含张三合成名水印", "embedded_text": "张三合成名", "basis_version": "req-v1", "derived_dimensions": True},
            {"figure_id": "F4", "number": "图3-3", "kind": "drawing", "block_id": "M1/B1", "caption": "缺图", "basis_version": "req-v1", "required": True, "content_sha256": "0" * 64},
        ],
    )
    result = validate_bound_plan(plan)
    codes = {e["code"] for e in result["errors"]}
    assert {"figure_stale_basis", "figure_number_duplicate", "figure_too_wide", "figure_identity_leak", "figure_block_unknown", "unverified_dimension_derived", "figure_missing_asset", "figure_sha_mismatch"} <= codes
    good = validate_bound_plan(sample_plan())
    assert good["ok"], good["errors"]


def test_schedule_out_of_range_and_long_heading_and_fonts() -> None:
    plan = sample_plan(
        schedule=[{"label": "越界行", "start": 25, "duration": 10}], figures=[],
        chapters=[{"chapter_id": "c", "title": "标" * 61, "render_blocks": []}],
    )
    result = validate_bound_plan(plan)
    assert {e["code"] for e in result["errors"]} == {"schedule_out_of_range"}
    assert [w["code"] for w in result["warnings"]] == ["heading_too_long"]
    assert validate_fonts(["SimSun", "MissingFontXYZ"], ["SimSun"]) == ["MissingFontXYZ"]


def test_nine_page_kinds_from_plan_and_render() -> None:
    pages = build_visual_pages(sample_plan())
    kinds = {page["kind"] for page in pages}
    assert set(NINE_PAGE_KINDS) <= kinds
    for page in pages:
        if page["kind"] in NINE_PAGE_KINDS:
            text = render_page_typ(page)
            assert page["component"] in text
    flow = next(p for p in pages if p["kind"] == "flowchart")
    assert flow["steps"] == ["放线", "安装", "调试"]
    site = next(p for p in pages if p["kind"] == "site_plan")
    assert "总平面图（授权原图）" in render_page_typ(site)
    with pytest.raises(ValueError, match="排程越界"):
        render_page_typ({"page_id": "x", "kind": "schedule_resource", "title": "t", "rows": [("a", 5, 10)], "total_days": 10})
    with pytest.raises(ValueError, match="缺图"):
        render_page_typ({"page_id": "y", "kind": "site_plan", "title": "t"})


def test_paper_size_option_and_main() -> None:
    assert paper_size("16:9") == (33.867, 19.05)
    assert paper_size("A3-Landscape") == (42.0, 29.7)
    main = render_main_typ(build_visual_pages(sample_plan()), paper="a4-landscape")
    assert "width: 29.7" in main and "height: 21.0" in main


def test_toc_pagination_42_chapters() -> None:
    entries = [(f"第{i:02d}章", f"ch{i}") for i in range(1, 43)]
    chunks = paginate_toc(entries, per_page=18)
    assert [len(c) for c in chunks] == [18, 18, 6]
    plan = sample_plan(chapters=[
        {"chapter_id": f"ch{i}", "title": f"第{i:02d}章标题", "render_blocks": [{"qualified_id": f"M/B{i}", "text": f"正文{i}"}]}
        for i in range(1, 43)
    ])
    pages = build_visual_pages(plan)
    toc_entries = [entry for page in pages if page["kind"] == "toc" for entry in page.get("toc_entries") or []]
    content_anchors = [str(p["page_id"]) for p in pages if p["kind"] not in ("toc", "cover")]
    # 目录按实际章节/页面生成并续页：锚点顺序与内容页完全一致、无遗漏。
    assert [anchor for _title, anchor in toc_entries] == content_anchors
    assert sum(1 for p in pages if p["kind"] == "toc") >= 2


def test_split_long_text_preserves_negation_numbers_and_blocks() -> None:
    long_sentence = "当环境温度低于5度时不得浇筑混凝土，且养护时间必须超过14天" + "并" * 220 + "。"
    text = "第一句普通说明。" + long_sentence + "第二句普通说明。" * 30
    result = split_long_text(text * 4, max_chars=200)
    assert result["blocked"]
    assert any("不得" in sentence and "14" in sentence for sentence in result["blocked_sentences"])
    joined = "".join(result["chunks"])
    assert long_sentence in joined


def test_prune_for_page_limit_exactly_one_over() -> None:
    blocks = []
    for i in range(9):
        blocks.append({"qualified_id": f"M/B{i}", "text": "甲" * 1000, "mandatory": i == 0, "scoring_evidence": i == 1})
    blocks.append({"qualified_id": "M/DUP", "text": "乙" * 1000, "duplicate_of": "M/B0"})
    blocks.append({"qualified_id": "M/OPT", "text": "丙" * 801, "essential": False})
    result = prune_for_page_limit(blocks, page_limit=10, chars_per_page=1000)
    assert result["pages_before"] == 11
    assert result["within_limit"] and result["pages_after"] <= 10
    kept_ids = {b["qualified_id"] for b in result["kept"]}
    assert {"M/B0", "M/B1"} <= kept_ids
    assert result["suggestions"] and all(s["reason"] for s in result["suggestions"])


def test_wrap_heading_first_paragraph_only() -> None:
    wrapped = wrap_heading_first_paragraph("= 标题\n\n首段第一行\n首段第二行\n\n次段不应绑定。\n")
    lines = wrapped.splitlines()
    assert lines[0] == "#block(sticky: true)["
    assert lines[1].startswith("= 标题")
    assert lines.index("]") > lines.index("首段第二行")
    assert "次段不应绑定。" in lines[lines.index("]") + 1:]


def test_check_build_binding() -> None:
    assert check_build_binding(report={"mode": "document", "pages": 3, "blockers": False}, mode="document", pdf_pages=3)["ok"]
    assert not check_build_binding(report=None, mode="document", pdf_pages=3)["ok"]
    bad = check_build_binding(report={"mode": "visual", "pages": 2, "blockers": False}, mode="document", pdf_pages=3)
    assert {e["code"] for e in bad["errors"]} == {"build_mode_mismatch", "build_pages_mismatch"}


def test_markdown_table_numbered_and_repeat_header() -> None:
    from tenderblueprint.typesetting.document import _markdown_to_typst

    converted, _warnings = _markdown_to_typst(
        "# 标题\n\n首段。\n\n| 项目 | 数值 |\n| --- | ---: |\n| 甲 | 1 |\n| 乙 | 2 |\n",
        "ch.md",
    )
    assert "table.header(repeat: true" in converted
    assert "[序号]" in converted and "[1]" in converted and "[2]" in converted


def test_committed_s47_example_plan() -> None:
    import json as _json

    plan = _json.loads((REPO / "examples" / "s47" / "plan.json").read_text(encoding="utf-8"))
    assert validate_bound_plan(plan)["ok"]
    kinds = {page["kind"] for page in build_visual_pages(plan)}
    assert set(NINE_PAGE_KINDS) <= kinds


def test_stress_samples_skipped_without_real_length_requirement() -> None:
    pytest.skip("无真实篇幅要求：300 页文字型/150 页图册型压力样本跳过，不复制段落凑页")


@needs_typst
def test_document_template_title_binding_long_table_and_indexes_compile(tmp_path: Path) -> None:
    work = tmp_path / "doc"
    work.mkdir()
    for name in ("base.typ", "components.typ"):
        shutil.copyfile(REPO / "templates" / "document" / name, work / name)
    long_rows = ", ".join(f"([行{i}],[值{i}])" for i in range(1, 80))
    (work / "main.typ").write_text(
        '#import "base.typ": tb-document\n'
        '#import "components.typ": tb-long-table\n'
        '#show: tb-document.with(title: "合成", show-figure-index: true)\n'
        "= 第一章\n"
        "首段文本，标题与首段不得拆页。\n\n"
        f"#tb-long-table(([项目], [数值]), ({long_rows}), caption: [长表], number: [1], row-numbers: true)\n",
        encoding="utf-8",
    )
    subprocess.run(["typst", "compile", str(work / "main.typ"), str(work / "out.pdf")], check=True, capture_output=True, timeout=120)
    from pypdf import PdfReader

    reader = PdfReader(str(work / "out.pdf"))
    assert len(reader.pages) >= 3
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "序号" in text and "长表" in text and "目录" in text


@needs_typst
def test_visual_nine_kinds_compile_and_pages_match(tmp_path: Path) -> None:
    plan = sample_plan()
    plan["figures"] = [dict(plan["figures"][0], asset="assets/node.svg")]
    pages = build_visual_pages(plan)
    work = tmp_path / "visual"
    (work / "pages").mkdir(parents=True)
    visual_tpl = REPO / "templates" / "visual"
    shutil.copyfile(visual_tpl / "base.typ", work / "base.typ")
    shutil.copyfile(visual_tpl / "layouts.typ", work / "layouts.typ")
    shutil.copyfile(visual_tpl / "themes" / "engineering.typ", work / "theme.typ")
    (work / "assets").mkdir(exist_ok=True)
    (work / "assets" / "node.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="60"><rect width="100" height="60" fill="#12304A"/></svg>',
        encoding="utf-8",
    )
    for page in pages:
        page["file"] = f"{page['page_id']}.typ"
        (work / "pages" / page["file"]).write_text(render_page_typ(page), encoding="utf-8")
    (work / "main.typ").write_text(render_main_typ(pages), encoding="utf-8")
    subprocess.run(["typst", "compile", str(work / "main.typ"), str(work / "out.pdf")], check=True, capture_output=True, timeout=180)
    from pypdf import PdfReader

    reader = PdfReader(str(work / "out.pdf"))
    assert len(reader.pages) == len(pages)


@needs_typst
def test_a3_insert_gate_in_build_document(tmp_path: Path) -> None:
    from tenderblueprint.typesetting.document import DocumentBuildError, build_document
    from tenderblueprint.workflow.state import init_project

    init_project(tmp_path, name="A3门禁合成")
    (tmp_path / "chapters").mkdir(exist_ok=True)
    (tmp_path / "chapters" / "01.typ").write_text("= 章节\n正文。\n", encoding="utf-8")
    config = {
        "title": "A3门禁合成", "bid_mode": "bright", "allow_a3_insert": False,
        "chapters": [{"id": "ch1", "title": "章节", "path": "chapters/01.typ", "paper": "a3"}],
    }
    (tmp_path / "data" / "document_config.json").write_text(__import__("json").dumps(config, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(DocumentBuildError) as exc:
        build_document(tmp_path, compile_pdf=False)
    assert exc.value.code == "a3_insert_not_allowed"
    config["allow_a3_insert"] = True
    (tmp_path / "data" / "document_config.json").write_text(__import__("json").dumps(config, ensure_ascii=False), encoding="utf-8")
    build_document(tmp_path, compile_pdf=False)
    main_text = (tmp_path / "typesetting" / "document" / "main.typ").read_text(encoding="utf-8")
    assert 'paper: "a3"' in main_text
