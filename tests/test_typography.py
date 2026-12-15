"""T04 排版校准测试：traditional 默认值、PDF 字号/行距/缩进实测、严格格式显式报错。

行距期望来自 Word 校准页实测（SimSun 10.5pt，Word 1.25 倍基线距约 17.02pt；
Typst leading 0.9383em）。PDF 几何复核依赖 typst + pdftotext，缺工具时 skip。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tenderblueprint.resources import resource_root
from tenderblueprint.typesetting.document import (
    DocumentBuildError,
    _bbox_pages,
    _font_check,
    _font_family_match,
    _group_bbox_lines,
    _measure_typography,
    _resolve_typography,
    _same_font_family,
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


def _bbox_backend_available() -> bool:
    """词框后端可用性（S60.1）：pdftotext -bbox 或 pdfplumber 任一可用即可测。

    pdftotext 可用性须实测 -bbox 词框冒烟，而非仅 shutil.which ——
    Xpdf 无 -bbox 输出时 which 非空但词框不可用，须走 pdfplumber 兜底。
    """
    import importlib.util

    if importlib.util.find_spec("pdfplumber") is not None:
        return True
    if shutil.which("pdftotext") is None:
        return False
    # 无 pdfplumber 时仅在 pdftotext -bbox 实测可用时才认为后端可用
    try:
        import subprocess as _sp
        import tempfile as _tf

        from tenderblueprint.cli import _minimal_smoke_pdf

        with _tf.TemporaryDirectory(prefix="tb-bbox-avail-") as _tmp:
            _pdf = Path(_tmp) / "smoke.pdf"
            _pdf.write_bytes(_minimal_smoke_pdf())
            _proc = _sp.run(
                [shutil.which("pdftotext"), "-bbox", str(_pdf), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
        return _proc.returncode == 0 and "<word" in (_proc.stdout or "")
    except Exception:
        return False


NEEDS_TYPST_PDFTEXT = pytest.mark.skipif(
    shutil.which("typst") is None or not _bbox_backend_available(),
    reason="需要 typst 与 pdftotext -bbox 或 pdfplumber 词框后端做 PDF 几何复核",
)


def require_simsun() -> None:
    """缺授权宋体时区分环境：几何通过类断言 skip，绝不删断言冒充通过。

    缺字体时实际构建的排版核验应为 unverified（见
    test_font_mismatch_in_pdf_objects_unverified），严格模式仍 blocker。
    GitHub Windows runner 上字体名义存在但字形/ToUnicode 不完整（pypdf
    抽取为 \\x00），文本与几何断言不可靠，显式 skip（S01）；本机 Windows
    完整字体环境不受此条件影响，真实运行。
    """
    if sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true":
        pytest.skip(
            "GitHub Windows runner 字体字形/ToUnicode 不完整，文本抽取不可靠，"
            "宋体几何断言显式跳过（不冒充通过）"
        )
    if shutil.which("typst") is None:
        pytest.skip("需要 typst")
    try:
        missing = _font_check(("SimSun", "SimHei"))
    except DocumentBuildError:
        missing = ["SimSun"]
    if missing:
        pytest.skip(f"缺少授权字体 {', '.join(missing)}，宋体几何断言待授权环境")


def _typst_has_font(family: str) -> bool:
    exe = shutil.which("typst")
    if exe is None:
        return False
    try:
        proc = subprocess.run(
            [exe, "fonts"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except Exception:
        return False
    return proc.returncode == 0 and family in (proc.stdout or "")


# 宋体校准度量用例：缺真实 SimSun 时显式 skip，不用开源替代字体度量冒充通过。
NEEDS_SIMSUN = pytest.mark.skipif(
    not _typst_has_font("SimSun"),
    reason="需要真实 SimSun 字体做宋体校准复核（CI 开源替代字体不冒充宋体度量）",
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


def test_noto_typst_leading_calibration() -> None:
    # Noto Serif CJK SC 仅 typst_leading 校准（自然行高 0.7290em，2026-12-10
    # Typst 0.15.1 实测）；Word 单倍未测，word_multiple 显式拒绝，不外推宋体。
    resolved = _resolve_typography(
        {
            "font_body": "Noto Serif CJK SC",
            "font_size_pt": 10.5,
            "line_spacing_mode": "typst_leading",
            "typst_leading_em": 0.9383,
        },
        legacy_present=False,
    )
    assert resolved["target_pitch_pt"] == pytest.approx(17.51, abs=0.01)
    with pytest.raises(DocumentBuildError) as exc:
        _resolve_typography(
            {
                "font_body": "Noto Serif CJK SC",
                "font_size_pt": 10.5,
                "line_spacing_mode": "word_multiple",
                "line_spacing_multiple": 1.25,
            },
            legacy_present=False,
        )
    assert exc.value.code == "typography_not_calibrated"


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
@NEEDS_SIMSUN
def test_pdf_traditional_typography_passes(tmp_path) -> None:
    require_simsun()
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
    require_simsun()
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
@NEEDS_SIMSUN
def test_exact_mode_pdf_pitch(tmp_path) -> None:
    require_simsun()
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
    # 同 test_anonymous：标题字体缺失或 GitHub Windows 字形不完整时标题文本不可靠（S01）。
    require_simsun()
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
    # 前置完整字体对：标题字体缺失/GitHub Windows 字形不完整时标题块误归 body（S01）。
    require_simsun()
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


# ---------------------------------------------------------------------------
# R3-04 逐语义块核验：混合局部错误、缺字体、固定行距、首段/跨页、非正文块
# ---------------------------------------------------------------------------


def _body_block(size=10.5, pitch=17.03, indent=21.0, page=1, text="正文段样本"):
    return {
        "kind": "body",
        "page": page,
        "pages": [page],
        "text": text,
        "lines": 5,
        "measured": {
            "font_size_pt": size,
            "pitch_pt": pitch,
            "indent_pt": indent,
        },
        "samples": {"lines": 5, "pitch_pairs": 4, "indent_pairs": 1},
        "problems": [],
        "status": "measured",
    }


def test_verdict_per_block_mixed_local_errors() -> None:
    expected = {"font_size_pt": 10.5, "pitch_pt": 17.03, "indent_pt": 21.0}
    non_body = [
        {"kind": "heading", "measured": {"font_size_pt": 16.0, "pitch_pt": 24.0, "indent_pt": 0.0}},
        {"kind": "table", "measured": {"font_size_pt": 10.5, "pitch_pt": 15.0, "indent_pt": 6.0}},
        {"kind": "list", "measured": {"font_size_pt": 10.5, "pitch_pt": 17.03, "indent_pt": -10.5}},
        {"kind": "caption", "measured": {"font_size_pt": 10.5, "pitch_pt": None, "indent_pt": 100.0}},
    ]
    # 局部字号错误：其余正文块与全篇聚合均正确，逐块判定必须 failed，
    # 非正文块的数值不得计入正文判定。
    mixed_size = {
        "status": "measured",
        "font_found": True,
        "measured": {"font_size_pt": 10.5, "pitch_pt": 17.03, "indent_pt": 21.0},
        "samples": {"body_lines": 20, "pitch_pairs": 16, "indent_pairs": 4},
        "blocks": [_body_block(), _body_block(size=12.0, text="局部大字号段"), *non_body],
    }
    status, problems = _typography_verdict(expected, mixed_size)
    assert status == "failed"
    assert any("正文块#2" in p and "字号" in p for p in problems)

    # 局部行距错误同理。
    mixed_pitch = {
        "status": "measured",
        "font_found": True,
        "measured": {"font_size_pt": 10.5, "pitch_pt": 17.03, "indent_pt": 21.0},
        "samples": {"body_lines": 20, "pitch_pairs": 16, "indent_pairs": 4},
        "blocks": [_body_block(), _body_block(pitch=27.13, text="局部宽行距段"), *non_body],
    }
    status, problems = _typography_verdict(expected, mixed_pitch)
    assert status == "failed"
    assert any("正文块#2" in p and "行基线距" in p for p in problems)

    # 局部缩进错误同理。
    mixed_indent = {
        "status": "measured",
        "font_found": True,
        "blocks": [_body_block(), _body_block(indent=0.0, text="局部无缩进段")],
    }
    status, problems = _typography_verdict(expected, mixed_indent)
    assert status == "failed"
    assert any("正文块#2" in p and "首行缩进" in p for p in problems)

    # 全块正确 + 非正文块数值偏离：必须 passed（表格/列表/题注不误判）。
    clean = {
        "status": "measured",
        "font_found": True,
        "blocks": [_body_block(), *non_body],
    }
    status, problems = _typography_verdict(expected, clean)
    assert status == "passed", problems


def test_font_family_match_weight_suffixes() -> None:
    # 子集化嵌入名带字重后缀（CI 实证 NotoSerifSC-ExtraLight/NotoSansSC-Thin）：
    # 同字族应匹配；未知后缀不匹配，宋体精确口径不放松（S01）。
    assert _font_family_match("notoserifscextralight", "notoserifsc")
    assert _font_family_match("notosansscthin", "notosanssc")
    assert _font_family_match("notoserifsc", "notoserifsc")
    assert _font_family_match("notoserifscbolditalic", "notoserifsc")
    # CID Identity 后缀（CI 编译 PDF 实证：NotoSerifSC-Regular-Identity-H）
    assert _font_family_match("notoserifscregularidentityh", "notoserifsc")
    assert _font_family_match("notoserifscidentityh", "notoserifsc")
    assert _font_family_match("notosansscregularidentityv", "notosanssc")
    assert _font_family_match("simsun", "simsun")
    assert not _font_family_match("simsunextb", "simsun")
    assert not _font_family_match("nsimsun", "simsun")
    assert not _font_family_match("notoserifsc", "simsun")
    assert not _font_family_match("", "simsun")
    assert not _font_family_match("simsun", "")
    assert _same_font_family("notoserifsc", "notoserifscextralight")
    assert not _same_font_family("simsun", "simhei")


def test_verdict_missing_font_and_no_body_unverified() -> None:
    expected = {"font_size_pt": 10.5, "pitch_pt": 17.03, "indent_pt": 21.0}
    # 缺字体/静默回退：数值即使正确也只能 unverified。
    missing_font = {
        "status": "measured",
        "font_found": False,
        "problems": ["正文字体「SimSun」未在 PDF 文字对象中发现，排版几何未验证"],
        "blocks": [_body_block()],
    }
    status, problems = _typography_verdict(expected, missing_font)
    assert status == "unverified"
    assert any("字体" in p for p in problems)

    # 无正文块样本。
    status, problems = _typography_verdict(
        expected,
        {"status": "measured", "font_found": True, "blocks": [
            {"kind": "heading", "measured": {"font_size_pt": 16.0, "pitch_pt": None, "indent_pt": 0.0}}
        ]},
    )
    assert status == "unverified"
    assert any("无正文块" in p for p in problems)


@NEEDS_TYPST_PDFTEXT
def test_font_mismatch_in_pdf_objects_unverified(tmp_path) -> None:
    # 用实际字体的 PDF 反查另一字体：文字对象里找不到期望字体即 unverified。
    require_simsun()
    project = make_typo_project(
        tmp_path, config_extra={"style_profile": "traditional"}
    )
    report = build_document(project)
    assert report["typography_checks"]["status"] == "passed", report["typography_checks"]
    pdf = project / "build" / "document" / "main.pdf"
    measured = _measure_typography(
        pdf,
        font_size_pt=10.5,
        indent_em=2,
        body_start_page=3,
        margin_x_cm=2.5,
        target_pitch_pt=17.03,
        font_body="FangSong",
        font_heading="SimHei",
        margin_y_cm=2.5,
    )
    assert measured["font_found"] is False
    status, problems = _typography_verdict(
        {"font_size_pt": 10.5, "pitch_pt": 17.03, "indent_pt": 21.0}, measured
    )
    assert status == "unverified"
    assert any("字体" in p for p in problems)


@NEEDS_TYPST_PDFTEXT
def test_mixed_local_font_size_detected(tmp_path) -> None:
    require_simsun()
    wrong = f"#text(size: 14pt)[{LONG_TEXT}]"
    chapter = (
        '#import "../base.typ": tb-block\n#tb-block("block-1")\n\n'
        f"= 工程概况\n\n{LONG_TEXT}\n\n{LONG_TEXT}\n\n{wrong}\n\n{LONG_TEXT}\n"
    )
    project = make_typo_project(tmp_path, chapter_text=chapter)
    report = build_document(project)
    checks = report["typography_checks"]
    assert checks["status"] == "failed", checks
    assert report["blockers"] is True
    assert any(i["code"] == "typography_failed" for i in report["issues"])
    assert any("字号" in p for p in checks["problems"])
    # 全篇聚合中位数仍为正确值——旧「过滤后中位数」路径会据此误判通过。
    assert checks["measured"]["font_size_pt"] == pytest.approx(10.5, abs=0.1)
    body_blocks = [b for b in checks["blocks"] if b["kind"] == "body"]
    assert any(
        b["measured"]["font_size_pt"] == pytest.approx(14.0, abs=0.1)
        and b["deviations"]["font_size_pt"] > 0.1
        for b in body_blocks
    )
    assert any(
        b["measured"]["font_size_pt"] == pytest.approx(10.5, abs=0.1)
        and not b["problems"]
        for b in body_blocks
    )


@NEEDS_TYPST_PDFTEXT
def test_mixed_local_line_spacing_detected(tmp_path) -> None:
    require_simsun()
    wrong = f"#par(leading: 1.9em)[{LONG_TEXT}]"
    chapter = (
        '#import "../base.typ": tb-block\n#tb-block("block-1")\n\n'
        f"= 工程概况\n\n{LONG_TEXT}\n\n{wrong}\n\n{LONG_TEXT}\n"
    )
    project = make_typo_project(tmp_path, chapter_text=chapter)
    report = build_document(project)
    checks = report["typography_checks"]
    assert checks["status"] == "failed", checks
    assert any("行基线距" in p for p in checks["problems"])
    assert checks["measured"]["pitch_pt"] == pytest.approx(
        checks["expected"]["pitch_pt"], abs=0.5
    )
    body_blocks = [b for b in checks["blocks"] if b["kind"] == "body"]
    assert any(
        b["measured"]["pitch_pt"] is not None
        and b["measured"]["pitch_pt"] > checks["expected"]["pitch_pt"] + 0.5
        for b in body_blocks
    )


@NEEDS_TYPST_PDFTEXT
def test_mixed_local_no_indent_detected(tmp_path) -> None:
    require_simsun()
    wrong = f"#par(first-line-indent: 0em)[{LONG_TEXT}]"
    chapter = (
        '#import "../base.typ": tb-block\n#tb-block("block-1")\n\n'
        f"= 工程概况\n\n{LONG_TEXT}\n\n{wrong}\n"
    )
    project = make_typo_project(tmp_path, chapter_text=chapter)
    report = build_document(project)
    checks = report["typography_checks"]
    assert checks["status"] == "failed", checks
    assert any("首行缩进" in p for p in checks["problems"])
    body_blocks = [b for b in checks["blocks"] if b["kind"] == "body"]
    assert any(
        b["measured"]["indent_pt"] == pytest.approx(0.0, abs=0.5)
        for b in body_blocks
    )


@NEEDS_TYPST_PDFTEXT
@pytest.mark.parametrize("exact_pt", [25, 28])
def test_exact_fixed_pitch_per_block(tmp_path, exact_pt) -> None:
    require_simsun()
    project = make_typo_project(
        tmp_path,
        config_extra={
            "line_spacing_mode": "exact",
            "line_spacing_exact_pt": exact_pt,
        },
    )
    report = build_document(project)
    checks = report["typography_checks"]
    assert checks["status"] == "passed", checks
    assert checks["measured"]["pitch_pt"] == pytest.approx(exact_pt, abs=0.5)
    body_blocks = [b for b in checks["blocks"] if b["kind"] == "body"]
    assert body_blocks
    for block in body_blocks:
        if block["measured"]["pitch_pt"] is not None:
            assert block["measured"]["pitch_pt"] == pytest.approx(exact_pt, abs=0.5)


@NEEDS_TYPST_PDFTEXT
def test_first_paragraph_and_cross_page_paragraph(tmp_path) -> None:
    require_simsun()
    cross_page = LONG_TEXT * 12
    chapter = (
        '#import "../base.typ": tb-block\n#tb-block("block-1")\n\n'
        f"= 工程概况\n\n{LONG_TEXT}\n\n{cross_page}\n"
    )
    project = make_typo_project(
        tmp_path,
        config_extra={"allow_cover": False, "allow_toc": False},
        chapter_text=chapter,
    )
    report = build_document(project)
    checks = report["typography_checks"]
    assert report["pages"] >= 2, report["pages"]
    assert checks["status"] == "passed", checks
    body_blocks = [b for b in checks["blocks"] if b["kind"] == "body"]
    # 文档首个正文块（标题后首段）：原生 all:true 首行缩进 21pt。
    first_body = body_blocks[0]
    assert first_body["measured"]["indent_pt"] == pytest.approx(21.0, abs=0.5)
    # 跨页段：同一语义块跨页合并，首行缩进与行距仍按段首/块内行距核验，
    # 续页首行不得被误判为缺缩进。
    cross = [b for b in body_blocks if len(b["pages"]) >= 2]
    assert cross, checks["blocks"]
    assert cross[0]["measured"]["indent_pt"] == pytest.approx(21.0, abs=0.5)
    assert cross[0]["measured"]["pitch_pt"] == pytest.approx(
        checks["expected"]["pitch_pt"], abs=0.5
    )


@NEEDS_TYPST_PDFTEXT
def test_table_list_caption_blocks_not_misjudged(tmp_path) -> None:
    require_simsun()
    cell_marker = "表格单元格专用标记文字循环填充内容。"
    chapter = (
        '#import "../base.typ": tb-block\n#tb-block("block-1")\n\n'
        "= 工程概况\n\n"
        f"{LONG_TEXT}\n\n"
        "#table(columns: (1fr, 1fr), [参数], [数值], "
        f"[{cell_marker * 6}], [420天])\n\n"
        "#figure(table(columns: (1fr), [内容]), caption: [测试题注文字])\n\n"
        f"- {LONG_TEXT}\n"
    )
    project = make_typo_project(tmp_path, chapter_text=chapter)
    report = build_document(project)
    checks = report["typography_checks"]
    assert checks["status"] == "passed", checks
    kinds = {b["kind"] for b in checks["blocks"]}
    assert {"heading", "body", "table", "list", "caption"} <= kinds
    for block in checks["blocks"]:
        if block["kind"] == "body":
            assert block["problems"] == []
            assert block["deviations"]["font_size_pt"] == pytest.approx(0.0, abs=0.1)
