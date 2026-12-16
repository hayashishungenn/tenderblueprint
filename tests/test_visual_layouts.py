"""16:9 版式组件编译测试。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.typesetting.visual import build_visual
from tenderblueprint.workflow.state import init_project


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


# 图片型默认字体 Source Han Sans：断言 blockers=False 的用例缺该字体会
# 触发 font_missing 阻断，故显式 skip（Ubuntu CI 仅装 Noto Sans CJK SC）。
NEEDS_SOURCE_HAN_SANS = pytest.mark.skipif(
    not _typst_has_font("Source Han Sans"),
    reason="需要 Source Han Sans 字体（该用例断言无字体阻断）",
)


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
@NEEDS_SOURCE_HAN_SANS
def test_visual_layouts_compile(tmp_path) -> None:
    init_project(tmp_path, name="版式测试")
    pages = [
        "#import \"../layouts.typ\": *\n#tb-cover([01 / 封面], [机电安装工程], [施工技术图册], [合成示例])",
        "#import \"../layouts.typ\": *\n#tb-kpi([02 / 指标], [关键指标], ((\"28,600 m²\", \"建筑面积\"), (\"420 天\", \"工期\")))",
        "#import \"../layouts.typ\": *\n#tb-image-text([03 / 图文], [施工部署], [按四个作业面组织施工。], visual: [工程图占位])",
        "#import \"../layouts.typ\": *\n#tb-process([04 / 工序], [主工序], ([预留预埋], [主干管], [调试验收]))",
        "#import \"../layouts.typ\": *\n#tb-compare([05 / 对比], [方案对比], [方案甲], [工期短], [方案乙], [成本低])",
        "#import \"../layouts.typ\": *\n#tb-table-page([06 / 参数], [主要参数], ([参数], [数值]), (([面积], [28,600]), ([工期], [420])))",
        "#import \"../layouts.typ\": *\n#tb-timeline([07 / 时间线], [阶段节点], (([第1月], [准备], [临设]), ([第3月], [主干管], [安装])))",
        "#import \"../layouts.typ\": *\n#tb-grid-2x2([08 / 四宫格], [管理要点], (([质量], [三检制]), ([安全], [作业许可]), ([进度], [周计划]), ([资源], [峰值控制])))",
        "#import \"../layouts.typ\": *\n#tb-image-gallery([09 / 三图], [工程图片], ([图一], [图二], [图三]))",
        "#import \"../layouts.typ\": *\n#tb-big-number([10 / 数字], [关键数字], \"420\", [日历天], [总工期合成示例])",
        "#import \"../layouts.typ\": *\n#tb-checklist([11 / 清单], [检查清单], ([临边防护], [漏保测试], [试压记录]))",
        "#import \"../layouts.typ\": *\n#tb-org([12 / 组织], [项目组织], [项目经理], ([技术负责人], [生产经理], [质量安全]))",
        "#import \"../layouts.typ\": *\n#tb-section-divider([13 / 章节], [施工部署], [总体安排])",
        "#import \"../layouts.typ\": *\n#tb-quote([14 / 引言], [质量是工程的生命线], [项目技术负责人])",
        "#import \"../layouts.typ\": *\n#tb-columns([15 / 双栏], [部署原则], [分区组织], [四个作业面], [穿插施工], [机电先行])",
        "#import \"../layouts.typ\": *\n#tb-definition-table([16 / 术语], [术语表], (([BIM], [建筑信息模型]), ([AHU], [空调机组])))",
        "#import \"../layouts.typ\": *\n#tb-status-board([17 / 状态], [手续状态], (([施工许可], [办理中], [建设单位]), ([消防审查], [待办], [建设单位])))",
        "#import \"../layouts.typ\": *\n#tb-gantt-strip([18 / 进度], [阶段进度], (([准备], 0, 30), ([主干管], 60, 100), ([调试], 260, 130)))",
        "#import \"../layouts.typ\": *\n#tb-toc-page([19 / 目录], [图册目录], ([工程概况], [施工部署], [进度计划]))",
        "#import \"../layouts.typ\": *\n#tb-contact-sheet([20 / 图集], [现场图片], ([图一], [图二], [图三], [图四], [图五], [图六]))",
        "#import \"../layouts.typ\": *\n#tb-arrow-flow([21 / 流程], [审批流程], ([申报], [受理], [审查], [批复]))",
        "#import \"../layouts.typ\": *\n#tb-metric-bar([22 / 指标条], [完成比例], (([预埋], 80, 100), ([主干管], 55, 100), ([调试], 30, 100)))",
        "#import \"../layouts.typ\": *\n#tb-party-list([23 / 单位], [参建单位], (([建设单位], [1], [项目管理]), ([施工单位], [1], [总承包])))",
        "#import \"../layouts.typ\": *\n#tb-warning-box([24 / 提示], [风险提示], [吊装作业需专项方案与专业复核。])",
        "#import \"../layouts.typ\": *\n#tb-two-images([25 / 双图], [方案对比图], [左图], [右图], left_caption: [图一], right_caption: [图二])",
        "#import \"../layouts.typ\": *\n#tb-wide-table([26 / 宽表], [设备清单], ([序号], [名称], [规格], [数量]), (([1], [设备一], [A], [2]), ([2], [设备二], [B], [3])))",
        "#import \"../layouts.typ\": *\n#tb-checklist-grid([27 / 清单格], [检查项], ([临边], [漏保], [试压], [保温]))",
        "#import \"../layouts.typ\": *\n#tb-pyramid([28 / 层级], [管理层级], ([决策层], [管理层], [执行层]))",
        "#import \"../layouts.typ\": *\n#tb-cycle([29 / 循环], [质量循环], ([计划], [执行], [检查], [改进]), cycle-note: [循环推进：计划→执行→检查→改进（页内步骤闭环口径）])",
        "#import \"../layouts.typ\": *\n#tb-summary-page([30 / 总结], [关键结论], ([工期可控], [质量合格], [安全受控]))",
    ]
    (tmp_path / "pages").mkdir(exist_ok=True)
    for i, text in enumerate(pages, 1):
        (tmp_path / "pages" / f"{i:02d}.typ").write_text(text, encoding="utf-8")
    config = {
        "title": "版式测试",
        "pages": [
            {"id": str(i), "title": ["封面", "指标", "成果", "工序", "对比", "参数", "时间线", "四宫格", "三图", "数字", "清单", "组织", "章节", "引言", "双栏", "术语", "状态", "进度", "目录", "图集", "流程", "指标条", "单位", "提示", "双图", "宽表", "清单格", "层级", "循环", "总结"][i - 1], "path": f"pages/{i:02d}.typ"}
            for i in range(1, 31)
        ],
        "max_pages": 30,
        "theme": "green",
    }
    write_json(tmp_path / "data" / "visual_config.json", config)
    report = build_visual(tmp_path)
    assert report["pages"] == 30
    assert report["theme"] == "green"
    assert report["blockers"] is False
    assert "#3D8B55" in (tmp_path / "typesetting" / "visual" / "theme.typ").read_text(encoding="utf-8")
    from pypdf import PdfReader

    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(tmp_path / "build" / "visual" / "main.pdf")).pages)
    for needle in (
        "机电安装工程", "28,600", "按四个作业面", "预留预埋", "方案甲", "主要参数",
        "阶段节点", "管理要点", "工程图片", "关键数字", "检查清单", "项目组织",
        "施工部署", "质量是工程", "部署原则", "术语表", "手续状态", "阶段进度",
    ):
        assert needle in text


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
@NEEDS_SOURCE_HAN_SANS
def test_review_question_and_toc_page_numbers(tmp_path) -> None:
    """S19：每页评审问题块四段同页；图册目录页带实际 PDF 页码。"""
    init_project(tmp_path, name="评审问题页测试")
    (tmp_path / "pages").mkdir(exist_ok=True)
    (tmp_path / "pages" / "01.typ").write_text(
        '#import "../layouts.typ": *\n'
        '#tb-review-question([01 / 评审], [进度可达性],'
        ' [评审问题标记：高峰时段资源是否够用],'
        ' [主图占位标记],'
        ' [依据标记：合成活动与班组峰值，时间范围为合成周期],'
        ' [结论标记：峰值可控（合成示例）])',
        encoding="utf-8",
    )
    (tmp_path / "pages" / "02.typ").write_text(
        '#import "../layouts.typ": *\n'
        '#tb-toc-page([02 / 目录], [图册目录],'
        ' (([评审问题页], [1]), ([目录页], [2])))',
        encoding="utf-8",
    )
    config = {
        "title": "评审问题页测试",
        "pages": [
            {"id": "1", "title": "进度可达性", "path": "pages/01.typ"},
            {"id": "2", "title": "图册目录", "path": "pages/02.typ"},
        ],
        "theme": "engineering",
    }
    write_json(tmp_path / "data" / "visual_config.json", config)
    report = build_visual(tmp_path)
    assert report["pages"] == 2
    assert report["blockers"] is False, report["issues"]
    assert abs(report["page_size_pt"][0] - 960.0) <= 1.0
    assert abs(report["page_size_pt"][1] - 540.0) <= 1.0
    index = {entry["title"]: entry["pdf_page"] for entry in report["page_index"]}
    assert index["进度可达性"] == 1
    assert index["图册目录"] == 2
    from pypdf import PdfReader

    reader = PdfReader(str(tmp_path / "build" / "visual" / "main.pdf"))
    page1 = reader.pages[0].extract_text() or ""
    page2 = reader.pages[1].extract_text() or ""
    for needle in ("评审问题标记", "主图占位标记", "依据标记", "结论标记"):
        assert needle in page1
    assert "评审问题页" in page2 and "目录页" in page2


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
@NEEDS_SOURCE_HAN_SANS
def test_additional_themes_compile(tmp_path) -> None:
    init_project(tmp_path, name="主题测试")
    (tmp_path / "pages").mkdir(exist_ok=True)
    (tmp_path / "pages" / "01.typ").write_text(
        '#import "../layouts.typ": *\n#tb-kpi([01 / 指标], [关键指标], (("1", "测试"),))',
        encoding="utf-8",
    )
    for theme in ("blue", "warm"):
        config = {
            "title": "主题测试",
            "theme": theme,
            "pages": [{"id": "1", "title": "指标", "path": "pages/01.typ"}],
        }
        write_json(tmp_path / "data" / "visual_config.json", config)
        report = build_visual(tmp_path)
        assert report["theme"] == theme
        assert report["blockers"] is False
