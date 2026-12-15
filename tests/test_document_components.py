"""A4 样式 profile 与正文组件编译测试。"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.typesetting.document import DocumentBuildError, build_document
from tenderblueprint.workflow.state import init_project


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_project(tmp_path: Path, profile: str | None = None) -> Path:
    init_project(tmp_path, name="组件测试")
    config = {
        "title": "组件测试技术标",
        "subtitle": "施工组织设计",
        "chapters": [{"id": "ch1", "title": "组件测试", "path": "chapters/01.typ"}],
    }
    if profile:
        config["style_profile"] = profile
    write_json(tmp_path / "data" / "document_config.json", config)
    (tmp_path / "chapters").mkdir(exist_ok=True)
    (tmp_path / "chapters" / "01.typ").write_text(
        '''#import "../components.typ": *

= 组件测试

#tb-param-table((([面积], [28,600], [m²], [合成]), ([工期], [420], [天], [合成])), caption: [参数表])
#tb-steps-table((([1], [预留预埋], [套管与预留洞]), ([2], [主干管], [坡向与阀门])), caption: [工序表])
#tb-check-table((([试压], [分区试压], [试压记录]),), caption: [检查表])
#tb-risk-table((([高处作业], [临边防护], [班前检查]),), caption: [风险表])
#tb-people-table((([项目经理], [1], [一级建造师]),), caption: [人员表])
#tb-evidence-table((([ev-1], [招标文件], [第 2 章], [工期]),), caption: [证据表])
#tb-note[本页为组件编译测试，数据为合成。]
#tb-metric-grid((("28,600 m²", "建筑面积"), ("420 天", "计划工期")))
#tb-numbered-steps(([施工准备], [预留预埋], [主干管安装]))
#tb-long-table(([序号], [名称], [说明]), range(1, 31).map(i => ([#i], [合成项 #i], [说明 #i])), caption: [长表])
#tb-attachment-index((([1], [合成附件一], [附件 A]),), caption: [附件索引测试])
#tb-revision-table((([V1], [2026-12-01], [初稿], [编制人]),), caption: [修订记录测试])
#tb-formula-block($ Q = p times n $, caption: [公式测试])
#tb-image-triplet([左图], [中图], [右图], caption: [三图测试])
#tb-toc()
#tb-landscape-page[横向页组件测试]
''',
        encoding="utf-8",
    )
    return tmp_path


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_components_compile(tmp_path) -> None:
    project = make_project(tmp_path, profile="traditional")
    report = build_document(project)
    assert report["pages"] >= 2
    assert report["text_chars"] > 0
    from pypdf import PdfReader

    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(project / "build" / "document" / "main.pdf")).pages)
    for needle in (
        "参数表",
        "工序表",
        "检查表",
        "风险表",
        "人员表",
        "证据表",
        "施工准备",
        "合成项 30",
        "附件索引测试",
        "修订记录测试",
        "公式测试",
        "三图测试",
        "横向页组件测试",
    ):
        assert needle in text


def _s19_test_fonts() -> tuple[str, str]:
    # This test is for pagination, not the SimSun/Word calibration.
    # Match installed open font family names explicitly (Linux uses CJK SC).
    families = set(subprocess.check_output(
        ["typst", "fonts"], encoding="utf-8",
    ).splitlines())
    for body, heading in (
        ("Noto Serif SC", "Noto Sans SC"),
        ("Noto Serif CJK SC", "Noto Sans CJK SC"),
        ("SimSun", "SimHei"),
    ):
        if {body, heading} <= families:
            return body, heading
    pytest.skip("S19 requires an installed CJK serif/sans font pair")


def make_s19_project(tmp_path: Path) -> Path:
    body_font, heading_font = _s19_test_fonts()
    init_project(tmp_path, name="S19页型测试")
    config = {
        "title": "S19合成测试技术标",
        "subtitle": "施工组织设计",
        "style_profile": "traditional",
        "font_body": body_font,
        "font_heading": heading_font,
        "line_spacing_mode": "typst_leading",
        "typst_leading_em": 0.9383,
        "chapters": [{"id": "ch1", "title": "长表与图题", "path": "chapters/01.typ"}],
    }
    write_json(tmp_path / "data" / "document_config.json", config)
    (tmp_path / "chapters").mkdir(exist_ok=True)
    (tmp_path / "chapters" / "01.typ").write_text(
        '''#import "../components.typ": *

= 长表与图题测试

本段为合成正文，用于提供多行排版样本：施工部署应结合现场条件分区分段组织，严格落实三检制与旁站值守，确保各工序衔接有序，图表编号与正文引用须逐项核对一致。

#tb-long-table(
  ([序号], [续页表头标记], [说明标记列]),
  range(1, 91).map(i => ([#i], [合成项标记 #i], [说明标记 #i])),
  caption: [长表续页题标记],
  number: [9-9],
  columns: (auto, 1fr, 1fr),
)

插图前合成填充段。

#v(17cm)

#tb-image-caption(
  block(height: 6cm)[图占位标记甲],
  caption: [图 9-1　图题标记甲],
  source: [合成来源标记],
)

正文手工引用图 9-1。插图后合成段落。
''',
        encoding="utf-8",
    )
    return tmp_path


@pytest.mark.skipif(shutil.which("pdftotext") is None and importlib.util.find_spec("pdfplumber") is None, reason="排版几何需 pdftotext -bbox 或 pdfplumber 兜底（S60.1；双后端缺失时 typography_unverified 阻断）")
@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_long_table_repeated_header_and_figure_caption_kept(tmp_path) -> None:
    """S19：长表续页重复列标题与题行；图片与图题、来源同页不分离。"""
    import re as _re

    project = make_s19_project(tmp_path)
    report = build_document(project)
    assert report["pages"] >= 4
    assert report["blockers"] is False, report["issues"]
    from pypdf import PdfReader

    pages_text = [
        _re.sub(r"[\s\u200b]+", "", p.extract_text() or "")
        for p in PdfReader(str(project / "build" / "document" / "main.pdf")).pages
    ]
    # 末行所在页必须同页重复列标题与跨列题行（续页可识别、题不分离）
    late_pages = [i for i, t in enumerate(pages_text) if "合成项标记85" in t]
    assert late_pages, "长表末行未在 PDF 文本中找到"
    for idx in late_pages:
        assert "续页表头标记" in pages_text[idx]
        assert "长表续页题标记" in pages_text[idx]
        assert "表9-9" in pages_text[idx]
    assert sum(t.count("续页表头标记") for t in pages_text) >= 2
    # 图占位、图题（含手工图号）、来源三者同页
    fig_pages = [i for i, t in enumerate(pages_text) if "图占位标记甲" in t]
    assert fig_pages, "图占位标记未在 PDF 文本中找到"
    for idx in fig_pages:
        assert "图9-1图题标记甲" in pages_text[idx]
        assert "合成来源标记" in pages_text[idx]


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
def test_strict_anonymous_profile(tmp_path) -> None:
    project = make_project(tmp_path, profile="strict-anonymous")
    report = build_document(project)
    assert report["anonymous"] is True
    assert report["font_body"] == "FangSong"


def test_missing_profile_rejected(tmp_path) -> None:
    project = make_project(tmp_path, profile="no-such-profile")
    with pytest.raises(DocumentBuildError) as exc:
        build_document(project)
    assert exc.value.code == "style_profile_missing"
