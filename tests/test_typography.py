"""T04 排版校准测试：traditional 默认值、PDF 字号/行距/缩进实测、严格格式显式报错。

行距期望来自 Word 校准页实测（SimSun 10.5pt，Word 1.25 倍基线距约 17.02pt；
Typst leading 0.9383em）。PDF 几何复核依赖 typst + pdftotext，缺工具时 skip。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tenderblueprint.resources import resource_root
from tenderblueprint.typesetting.document import (
    DocumentBuildError,
    _bbox_pages,
    _group_bbox_lines,
    _resolve_typography,
    _typography_verdict,
    build_document,
)
from tenderblueprint.typesetting.style_map import map_docx_style
from tenderblueprint.workflow.state import init_project

LONG_TEXT = (
    "本工程为某医院综合楼机电安装工程，建筑面积约28600平方米，包含给排水、暖通空调、"
    "电气照明与消防报警系统。施工部署按地下车库、门诊区、住院区、屋面设备区四个作业面"
    "组织，关键工序包括预留预埋、支吊架安装、主干管敷设、设备就位与系统调试。质量控制"
    "执行三检制，每道工序完成后由班组自检、质检员复检与监理工程师终检，检验记录随工程"
    "进度同步归档。安全文明施工实行分区管理，临设布置与材料堆场避开消防通道。"
)

MARGIN_PT = 2.5 * 72.0 / 2.54
NEEDS_TYPST_PDFTEXT = pytest.mark.skipif(
    shutil.which("typst") is None or shutil.which("pdftotext") is None,
    reason="需要 typst 与 pdftotext(Poppler) 做 PDF 几何复核",
)


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_typo_project(
    tmp_path: Path,
    *,
    config_extra: dict | None = None,
    chapter_text: str | None = None,
    chapter_name: str = "01.typ",
) -> Path:
    init_project(tmp_path, name="排版测试")
    config: dict = {
        "title": "排版校准测试标",
        "subtitle": "施工组织设计",
        "tenderer": "某安装工程有限公司",
        "date": "2026年12月",
        "chapters": [{"id": "ch1", "title": "工程概况", "path": f"chapters/{chapter_name}"}],
    }
    config.update(config_extra or {})
    write_json(tmp_path / "data" / "document_config.json", config)
    (tmp_path / "chapters").mkdir(exist_ok=True)
    body = chapter_text or (
        '#import "../base.typ": tb-block\n#tb-block("block-1")\n\n'
        f"= 工程概况\n\n{LONG_TEXT}\n\n{LONG_TEXT}\n"
    )
    (tmp_path / "chapters" / chapter_name).write_text(body, encoding="utf-8")
    return tmp_path


def pdf_lines(pdf: Path, page_number: int) -> list[dict]:
    pages, _sizes, _version = _bbox_pages(pdf)
    assert pages and page_number <= len(pages)
    return _group_bbox_lines(pages[page_number - 1], 3.15)


# ---------------------------------------------------------------------------
# 配置与校准常数（无需编译）
# ---------------------------------------------------------------------------


def test_traditional_profile_defaults() -> None:
    profile = json.loads(
        (resource_root("templates") / "document" / "profiles" / "traditional.json").read_text(
            encoding="utf-8"
        )
    )
    assert profile["font_body"] == "SimSun"
    assert profile["font_heading"] == "SimHei"
    assert profile["font_size_pt"] == 10.5
    assert profile["line_spacing_mode"] == "word_multiple"
    assert profile["line_spacing_multiple"] == 1.25
    assert profile["first_line_indent_em"] == 2
    assert "line_spacing" not in profile


def test_resolve_word_multiple_calibration() -> None:
    simsun = _resolve_typography(
        {"font_body": "SimSun", "font_size_pt": 10.5, "strict_format": True},
        legacy_present=False,
    )
    assert simsun["mode"] == "word_multiple"
    assert simsun["multiple"] == 1.25
    assert simsun["leading_em"] == pytest.approx(0.9383, abs=0.001)
    assert simsun["target_pitch_pt"] == pytest.approx(17.03, abs=0.05)

    fangsong = _resolve_typography(
        {
            "font_body": "FangSong",
            "font_size_pt": 12,
            "line_spacing_mode": "word_multiple",
            "line_spacing_multiple": 1.25,
        },
        legacy_present=False,
    )
    assert fangsong["target_pitch_pt"] == pytest.approx(19.46, abs=0.1)


def test_resolve_exact_and_legacy() -> None:
    exact = _resolve_typography(
        {
            "font_body": "SimSun",
            "font_size_pt": 10.5,
            "line_spacing_mode": "exact",
            "line_spacing_exact_pt": 20,
        },
        legacy_present=False,
    )
    assert exact["leading_em"] == pytest.approx(20 / 10.5 - 0.6838, abs=0.001)
    assert exact["target_pitch_pt"] == 20.0

    legacy = _resolve_typography(
        {"font_body": "SimSun", "font_size_pt": 10.5, "line_spacing": 1.55},
        legacy_present=True,
    )
    assert legacy["mode"] == "typst_leading"
    assert legacy["legacy_line_spacing_used"] is True
    assert legacy["leading_em"] == 1.55


def test_strict_legacy_and_ambiguous_rejected() -> None:
    with pytest.raises(DocumentBuildError) as strict_exc:
        _resolve_typography(
            {"font_body": "SimSun", "font_size_pt": 10.5, "strict_format": True, "line_spacing": 1.55},
            legacy_present=True,
        )
    assert strict_exc.value.code == "typography_legacy_line_spacing_strict"

    with pytest.raises(DocumentBuildError) as amb_exc:
        _resolve_typography(
            {
                "font_body": "SimSun",
                "font_size_pt": 10.5,
                "line_spacing_mode": "word_multiple",
                "line_spacing_multiple": 1.25,
                "line_spacing": 1.55,
            },
            legacy_present=True,
        )
    assert amb_exc.value.code == "typography_line_spacing_ambiguous"


def test_uncalibrated_font_rejected(tmp_path) -> None:
    project = make_typo_project(
        tmp_path, config_extra={"font_body": "Comic Sans MS", "font_size_pt": 10.5}
    )
    with pytest.raises(DocumentBuildError) as exc:
        build_document(project)
    assert exc.value.code == "typography_not_calibrated"


def test_strict_legacy_config_rejected(tmp_path) -> None:
    project = make_typo_project(
        tmp_path,
        config_extra={"strict_format": True, "line_spacing": 1.55},
    )
    with pytest.raises(DocumentBuildError) as exc:
        build_document(project)
    assert exc.value.code == "typography_legacy_line_spacing_strict"


def test_typography_verdict_failure() -> None:
    expected = {"font_size_pt": 10.5, "pitch_pt": 17.03, "indent_pt": 21.0}
    measured = {
        "measured": {"font_size_pt": 10.5, "pitch_pt": 23.45, "indent_pt": 21.0},
        "samples": {"body_lines": 20, "pitch_pairs": 12, "indent_pairs": 4},
    }
    status, problems = _typography_verdict(expected, measured)
    assert status == "failed"
    assert any("基线距" in p for p in problems)


def test_style_map_word_rules() -> None:
    base_style = {
        "sections": [{"page_width_cm": 21, "page_height_cm": 29.7}],
        "styles": {
            "Normal": {
                "font_name": "SimSun",
                "size_pt": 10.5,
                "line_spacing_rule": "MULTIPLE",
                "line_spacing_multiple": 1.25,
                "line_spacing_exact_pt": None,
                "first_line_indent_pt": 21,
            }
        },
    }
    prof = map_docx_style(base_style)
    assert prof["line_spacing_mode"] == "word_multiple"
    assert prof["line_spacing_multiple"] == 1.25
    assert prof["first_line_indent_em"] == 2

    exact_style = json.loads(json.dumps(base_style))
    exact_style["styles"]["Normal"].update(
        {"line_spacing_rule": "EXACTLY", "line_spacing_multiple": None, "line_spacing_exact_pt": 28}
    )
    exact_prof = map_docx_style(exact_style)
    assert exact_prof["line_spacing_mode"] == "exact"
    assert exact_prof["line_spacing_exact_pt"] == 28

    missing_style = json.loads(json.dumps(base_style))
    missing_style["styles"]["Normal"].update(
        {"line_spacing_rule": None, "line_spacing_multiple": None, "first_line_indent_pt": None}
    )
    missing_prof = map_docx_style(missing_style)
    assert "line_spacing_mode" not in missing_prof
    assert "未提取到行距" in missing_prof["notes"]
    assert "1.55" not in json.dumps(missing_prof, ensure_ascii=False)


def test_allow_bold_false_rejects_bold(tmp_path) -> None:
    project = make_typo_project(
        tmp_path,
        config_extra={"allow_bold": False},
        chapter_text="# 工程概况\n\n本工程**重点**为综合楼机电安装。\n",
        chapter_name="01.md",
    )
    with pytest.raises(DocumentBuildError) as exc:
        build_document(project)
    assert exc.value.code == "typography_bold_forbidden"


# ---------------------------------------------------------------------------
# 最终 PDF 实测（typst + pdftotext）
# ---------------------------------------------------------------------------


@NEEDS_TYPST_PDFTEXT
def test_pdf_traditional_typography_passes(tmp_path) -> None:
    project = make_typo_project(
        tmp_path, config_extra={"style_profile": "traditional"}
    )
    report = build_document(project)
    checks = report["typography_checks"]
    assert checks["status"] == "passed", checks
    assert checks["mode"] == "word_multiple"
    assert checks["leading_em"] == pytest.approx(0.9383, abs=0.001)
    assert checks["measured"]["font_size_pt"] == pytest.approx(10.5, abs=0.1)
    assert checks["measured"]["pitch_pt"] == pytest.approx(
        checks["expected"]["pitch_pt"], abs=0.5
    )
    assert checks["measured"]["indent_pt"] == pytest.approx(21.0, abs=0.5)
    assert report["blockers"] is False, report["issues"]

    # 标题后首段缩进：正文页标题行之后的第一正文行 x0 应比次行大 21pt 左右。
    pdf = project / "build" / "document" / "main.pdf"
    lines = pdf_lines(pdf, 3)
    heading_idx = next(
        i for i, ln in enumerate(lines) if "工程概况" in ln["text"] and ln["h"] > 14
    )
    first_body = lines[heading_idx + 1]
    second_body = lines[heading_idx + 2]
    assert first_body["x0"] - second_body["x0"] == pytest.approx(21.0, abs=0.5)


@NEEDS_TYPST_PDFTEXT
def test_table_caption_list_no_body_indent(tmp_path) -> None:
    cell_marker = "表格单元格专用标记文字循环填充内容。"
    chapter = (
        '#import "../base.typ": tb-block\n#tb-block("block-1")\n\n'
        "= 工程概况\n\n"
        f"{LONG_TEXT}\n\n"
        f"#table(columns: (1fr, 1fr), [参数], [数值], [{cell_marker * 6}], [420天])\n\n"
        "#figure(table(columns: (1fr), [内容]), caption: [测试题注文字])\n\n"
        f"- {LONG_TEXT}\n"
    )
    project = make_typo_project(tmp_path, chapter_text=chapter)
    report = build_document(project)
    assert report["pages"] >= 3
    pdf = project / "build" / "document" / "main.pdf"
    # 正文/表格/图注/列表均在正文页（第 3 页起）；合并所有正文页行做断言。
    all_lines: list[dict] = []
    for page_no in range(3, report["pages"] + 1):
        all_lines.extend(pdf_lines(pdf, page_no))
    # 标题行不缩进：标题 x0 贴左页边距。
    heading = next(ln for ln in all_lines if "工程概况" in ln["text"] and ln["h"] > 14)
    assert heading["x0"] == pytest.approx(MARGIN_PT, abs=2.0)
    # 表格单元格各行同边对齐（无首行 +21 跳变）：含专用标记的行 x0 应一致。
    cell_lines = [ln for ln in all_lines if "专用标记" in ln["text"]]
    assert len(cell_lines) >= 3
    xs = [ln["x0"] for ln in cell_lines]
    assert max(xs) - min(xs) < 1.5
    assert abs(xs[0] - (MARGIN_PT + 21.0)) > 3.0
    # 题注行不按正文缩进 21pt 放置（居中或贴边均可，唯独不是边距+21）。
    caption = next(ln for ln in all_lines if "测试题注" in ln["text"])
    assert abs(caption["x0"] - (MARGIN_PT + 21.0)) > 3.0
    # 列表项首行不按正文缩进 21pt 放置：题注之后的首个正文行即列表首行。
    caption_idx = next(
        i for i, ln in enumerate(all_lines) if "测试题注" in ln["text"]
    )
    list_first = all_lines[caption_idx + 1]
    assert abs(list_first["x0"] - (MARGIN_PT + 21.0)) > 3.0


@NEEDS_TYPST_PDFTEXT
def test_exact_mode_pdf_pitch(tmp_path) -> None:
    project = make_typo_project(
        tmp_path,
        config_extra={
            "line_spacing_mode": "exact",
            "line_spacing_exact_pt": 20,
        },
    )
    report = build_document(project)
    checks = report["typography_checks"]
    assert checks["status"] == "passed", checks
    assert checks["measured"]["pitch_pt"] == pytest.approx(20.0, abs=0.5)


@NEEDS_TYPST_PDFTEXT
def test_no_cover_no_toc(tmp_path) -> None:
    project = make_typo_project(
        tmp_path,
        config_extra={"allow_cover": False, "allow_toc": False},
        chapter_text="#import \"../base.typ\": tb-block\n\n= 工程概况\n\n短段落一行。\n",
    )
    report = build_document(project)
    assert report["page_index"][0]["start_page"] == 1
    from pypdf import PdfReader

    text = "\n".join(
        (page.extract_text() or "")
        for page in PdfReader(str(project / "build" / "document" / "main.pdf")).pages
    )
    assert "目录" not in text
    assert "工程概况" in text


@NEEDS_TYPST_PDFTEXT
def test_strict_unverified_blocks(tmp_path) -> None:
    # 严格模式 + 无多行正文段（每段仅一行）：行距/缩进无样本 → 未验证即 blocker。
    project = make_typo_project(
        tmp_path,
        config_extra={"style_profile": "traditional"},
        chapter_text='#import "../base.typ": tb-block\n\n= 工程概况\n\n短句一行。\n\n又一短句。\n',
    )
    report = build_document(project)
    checks = report["typography_checks"]
    assert checks["status"] == "unverified", checks
    assert report["blockers"] is True
    assert any(i["code"] == "typography_unverified" for i in report["issues"])
