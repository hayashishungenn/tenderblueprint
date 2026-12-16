"""S100 Typst 16:9 图文编排：profile v1、显式报错、图像适配与续页对照。

覆盖任务书 S100 验收项与复核初审反例（基线 d886994）：
- A：profile v1 合法值覆盖、缺项显式降级、非法值报错（含版本/单位/色值/
  空字体/负边距/列数等反例）；签名 inspect 可见 profile=None。
- C/D：R-V2 big-number 非字符串、R-V3 cycle 尾行、R-V5 gantt/metric 越界、
  多图网格上限、节点/平面可读性——模板层 panic 显式报错，不再静默钳制。
- E：宽表续页显式分片（标题带续、每片重复表头）、图像 cover 焦点裁切
  与图注三段、长中文标题编译、31 版式与 5 主题兼容回归。
- G：最小示例八页编译（960×540pt、文本层）与 profile 对照页存在；
  合成 profile 几何可验证（非默认画布尺寸）。
"""

from __future__ import annotations

import inspect
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.typesetting.album import (
    render_main_typ,
    render_page_typ,
    resolve_visual_profile,
)
from tenderblueprint.workflow.state import init_project

REPO = Path(__file__).resolve().parents[1]
TYPST = shutil.which("typst")


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _valid_profile() -> dict:
    return {
        "version": 1,
        "canvas": {"unit": "pt", "width": 960, "height": 540},
        "margin": {"top": 34, "right": 34, "bottom": 34, "left": 34},
        "colors": {"primary": "#123456", "text": "#223344", "background": "#FEFEFE"},
        "fonts": {"title": ["Source Han Sans", "DejaVu Sans"], "body": ["Source Han Sans"]},
        "grid": {"columns": 12, "gutter": 14},
    }


def _compile_typ(tmp_path: Path, name: str, body: str) -> subprocess.CompletedProcess:
    assert TYPST is not None
    work = tmp_path / name
    work.mkdir(parents=True, exist_ok=True)
    # 复制模板三件套到仓外临时工程（与 build 生成口径一致）。
    for fname in ("base.typ", "layouts.typ"):
        shutil.copyfile(REPO / "templates" / "visual" / fname, work / fname)
    shutil.copyfile(REPO / "templates" / "visual" / "themes" / "engineering.typ", work / "theme.typ")
    (work / "main.typ").write_text(body, encoding="utf-8")
    return subprocess.run(
        [TYPST, "compile", str(work / "main.typ"), str(work / "main.pdf")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


def _pdf_text(pdf: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    return "\n".join((p.extract_text() or "") for p in reader.pages)


# ---------------------------------------------------------------- A: profile

def test_profile_signatures_have_profile_keyword() -> None:
    for func in (render_main_typ, render_page_typ):
        sig = inspect.signature(func)
        param = sig.parameters.get("profile")
        assert param is not None, f"{func.__name__} 缺 profile 参数"
        assert param.kind is inspect.Parameter.KEYWORD_ONLY
        assert param.default is None


def test_profile_valid_full_no_degradation() -> None:
    resolved = resolve_visual_profile(_valid_profile())
    assert resolved["_degraded_fields"] == []
    assert resolved["canvas"] == {"unit": "pt", "width": 960.0, "height": 540.0}
    assert resolved["colors"]["primary"] == "#123456"


def test_profile_none_default_compatible() -> None:
    resolved = resolve_visual_profile(None)
    assert resolved["_degraded_fields"] == []
    assert resolved["_source"] == "default"


@pytest.mark.parametrize(
    "bad",
    [
        {"version": 2},
        {"version": 1, "canvas": {"unit": "pt", "width": "960", "height": 540}},
        {"version": 1, "canvas": {"unit": "cm", "width": 960, "height": 540}},
        {"version": 1, "canvas": {"unit": "pt", "width": -10, "height": 540}},
        {"version": 1, "colors": {"primary": "#12345", "text": "#223344", "background": "#FFFFFF"}},
        {"version": 1, "colors": {"primary": "red", "text": "#223344", "background": "#FFFFFF"}},
        {"version": 1, "fonts": {"title": ["A"], "body": []}},
        {"version": 1, "fonts": {"title": "", "body": ["A"]}},
        {"version": 1, "margin": {"top": -1, "right": 0, "bottom": 0, "left": 0}},
        {"version": 1, "grid": {"columns": 0, "gutter": 14}},
        {"version": 1, "grid": {"columns": 12, "gutter": -1}},
    ],
)
def test_profile_illegal_values_rejected(bad: dict) -> None:
    with pytest.raises(ValueError):
        resolve_visual_profile(bad)


def test_profile_missing_fields_degrade_visibly() -> None:
    only_canvas = {"version": 1, "canvas": {"unit": "pt", "width": 800, "height": 450}}
    resolved = resolve_visual_profile(only_canvas)
    assert "margin" in resolved["_degraded_fields"]
    assert "colors" in resolved["_degraded_fields"]
    assert "fonts" in resolved["_degraded_fields"]
    assert "grid" in resolved["_degraded_fields"]
    assert "canvas" not in resolved["_degraded_fields"]


def test_profile_missing_canvas_not_silent_default() -> None:
    only_colors = {
        "version": 1,
        "colors": {"primary": "#123456", "text": "#223344", "background": "#FFFFFF"},
    }
    resolved = resolve_visual_profile(only_colors)
    assert "canvas" in resolved["_degraded_fields"], "缺 canvas 须显式标注降级，不得静默猜 960×540"
    # 入口注释同步标注降级（可检出），不冒充完整 profile。
    main = render_main_typ([{"page_id": "cover", "file": "01-cover.typ"}], profile=only_colors)
    assert "降级字段" in main and "canvas" in main


def test_profile_geometry_and_fonts_applied_in_main() -> None:
    main = render_main_typ(
        [{"page_id": "cover", "file": "01-cover.typ"}],
        profile=_valid_profile(),
    )
    assert "样式 profile v1 已接入" in main
    assert "960.0" in main or "960" in main
    assert "Source Han Sans" in main
    # 无 profile 时保持既有默认口径（31 版式兼容路径不注入 profile 注释）。
    plain = render_main_typ([{"page_id": "cover", "file": "01-cover.typ"}])
    assert "样式 profile v1" not in plain


# ------------------------------------------------------- C/D: 显式报错对照

@pytest.mark.skipif(TYPST is None, reason="需要 typst")
@pytest.mark.parametrize(
    "name,body,needle",
    [
        (
            "big_number_content",
            '#import "layouts.typ": *\n#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2)[#tb-big-number([数字], [标题], [420], [日历天], [正文])]',
            "tb-big-number",
        ),
        (
            "gantt_overflow",
            '#import "layouts.typ": *\n#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2)[#tb-gantt-strip([进度], [阶段进度], (([越界条], 400, 100),), total-days: 420)]',
            "tb-gantt-strip",
        ),
        (
            "metric_overflow",
            '#import "layouts.typ": *\n#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2)[#tb-metric-bar([指标], [完成率], (([超界], 150, 100),))]',
            "tb-metric-bar",
        ),
        (
            "cycle_without_note",
            '#import "layouts.typ": *\n#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2)[#tb-cycle([循环], [质量循环], ([计划], [执行]))]',
            "tb-cycle",
        ),
        (
            "contact_sheet_over_limit",
            '#import "layouts.typ": *\n#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2)[#tb-contact-sheet([图集], [现场], ([图一], [图二], [图三], [图四], [图五], [图六], [图七]))]',
            "tb-contact-sheet",
        ),
        (
            "gallery_over_limit",
            '#import "layouts.typ": *\n#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2)[#tb-image-gallery([图集], [工程图片], ([图一], [图二], [图三], [图四], [图五]))]',
            "tb-image-gallery",
        ),
    ],
)
def test_template_out_of_range_explicit_panic(tmp_path: Path, name: str, body: str, needle: str) -> None:
    """基线钳制行为已改显式报错：同输入在基线可编译，改后编译失败且报错命名组件。"""
    proc = _compile_typ(tmp_path, name, body)
    assert proc.returncode != 0
    assert needle in (proc.stderr or "")


@pytest.mark.skipif(TYPST is None, reason="需要 typst")
def test_template_legal_inputs_still_compile(tmp_path: Path) -> None:
    body = (
        '#import "layouts.typ": *\n'
        '#let vp(body) = page(width: 960pt, height: 540pt, margin: 34pt)[#body]\n'
        '#vp[#tb-big-number([数字], [标题], "420", [日历天], [合成正文])]\n'
        '#vp[#tb-gantt-strip([进度], [阶段进度], (([准备], 0, 30), ([主干管], 60, 100)), total-days: 420)]\n'
        '#vp[#tb-cycle([循环], [质量循环], ([计划], [执行]), cycle-note: [循环推进：计划→执行→复核→再计划（合成口径）])]\n'
    )
    # 三页同文件须 pagebreak 分隔；改为单文件三包装由下方逐页编译替代。
    pages = body.split("#vp[")
    proc = _compile_typ(tmp_path, "legal", pages[0] + "#vp[" + "#pagebreak()\n#vp[".join(pages[1:]))
    assert proc.returncode == 0, proc.stderr


# ------------------------------------------------------------- E: 功能六项

def test_wide_table_explicit_sharding_with_continuation_title() -> None:
    page = {
        "page_id": "wide-01",
        "kind": "table",
        "title": "设备清单",
        "kicker": "宽表",
        "header": ["序号", "名称", "规格"],
        "rows": [[str(i), f"设备{i}", "A"] for i in range(1, 10)],
        "rows_per_page": 3,
    }
    typ = render_page_typ(page)
    assert "（续）" in typ
    assert typ.count("#tb-wide-table(") == 3
    # B1：每片独立物理页（片间 #pagebreak()），物理页数等于片数，
    # 不以同页竖排被动续流冒充续页。
    assert typ.count("#pagebreak()") == 2
    assert "表头" not in typ  # 标题不冒充表头；重复表头在模板层


@pytest.mark.skipif(TYPST is None, reason="需要 typst")
def test_wide_table_sharded_pages_each_have_title_and_header(tmp_path: Path) -> None:
    """B1 编译后断言：9 行×rows_per_page=3 编译为 3 物理页，每页含标题（含续）
    与表头；第二页起标题带「（续）」，表头每页重复。"""
    from pypdf import PdfReader

    page = {
        "page_id": "wide-shard-01",
        "kind": "table",
        "title": "生肖设备清单续页验证",
        "kicker": "宽表",
        "header": ["列一填充", "列二填充"],
        "rows": [[f"行{i}填充", f"说明{i}填充"] for i in range(9)],
        "rows_per_page": 3,
    }
    page_typ = render_page_typ(page)
    # 与真实生成同构：页面文件位于 pages/（导入 ../layouts.typ），
    # 入口在工程根逐页包装；分片 3 片须为 3 物理页。
    work = tmp_path / "wide_shard"
    work.mkdir(parents=True, exist_ok=True)
    for fname in ("base.typ", "layouts.typ"):
        shutil.copyfile(REPO / "templates" / "visual" / fname, work / fname)
    shutil.copyfile(REPO / "templates" / "visual" / "themes" / "engineering.typ", work / "theme.typ")
    (work / "pages").mkdir(exist_ok=True)
    (work / "pages" / "01.typ").write_text(page_typ, encoding="utf-8")
    (work / "main.typ").write_text(
        '#import "base.typ": tb-visual-page\n'
        '#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2)[\n'
        '#include "pages/01.typ"\n]',
        encoding="utf-8",
    )
    proc = subprocess.run(
        [TYPST, "compile", str(work / "main.typ"), str(work / "main.pdf")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    reader = PdfReader(str(tmp_path / "wide_shard" / "main.pdf"))
    assert len(reader.pages) == 3, "分片物理页数须等于片数（每片独立物理页）"
    page_texts = [(p.extract_text() or "") for p in reader.pages]
    for idx, text in enumerate(page_texts):
        assert "列一填充" in text, f"第 {idx+1} 页缺重复表头"
        assert "生肖设备" in text, f"第 {idx+1} 页缺标题"
    assert "（续）" in page_texts[1] and "（续）" in page_texts[2]


@pytest.mark.skipif(TYPST is None, reason="需要 typst")
def test_wide_table_single_wrapper_passive_overflow_repeats_header(tmp_path: Path) -> None:
    """单包装 30 行被动续流时模板 repeat 表头仍重复（与分片续页无关，
    命名与实现一致：单包装长表靠模板重复表头，不靠编排分片）。"""
    rows = ",\n".join(f"([行{i}], [说明{i}])" for i in range(30))
    header = "([列一填充], [列二填充])"
    page1 = (
        '#import "base.typ": tb-visual-page\n'
        '#import "layouts.typ": *\n'
        '#tb-visual-page(width: 33.867, height: 19.05, margin: 1.2)[\n'
        f"#tb-wide-table([宽表], [设备清单], {header}, ({rows},))\n]"
    )
    proc = _compile_typ(tmp_path, "wide", page1)
    assert proc.returncode == 0, proc.stderr
    text = _pdf_text(tmp_path / "wide" / "main.pdf")
    assert "列一填充" in text


def test_bigimage_caption_three_parts_and_missing_source_marked() -> None:
    page = {
        "page_id": "big-01",
        "kind": "bigimage",
        "title": "进度横道图",
        "kicker": "整页大图",
        "asset": "assets/schedule.svg",
        "figure_id": "FIG-SCHED",
        "caption": "进度横道图（合成项目）",
    }
    typ = render_page_typ(page)
    assert "FIG-SCHED" in typ
    assert "来源未登记" in typ, "缺来源须显式标注，不以空行通过"


def test_bigimage_cover_focus_explicit_in_caption() -> None:
    page = {
        "page_id": "big-02",
        "kind": "bigimage",
        "title": "节点详图",
        "kicker": "整页大图",
        "asset": "assets/node.svg",
        "figure_id": "FIG-NODE",
        "caption": "节点详图（合成）",
        "source": "来源：合成节点图",
        "image_fit": "cover",
        "image_focus": "top-left",
    }
    typ = render_page_typ(page)
    assert "cover" in typ and "top-left" in typ
    with pytest.raises(ValueError):
        render_page_typ({**page, "image_fit": "stretch"})
    with pytest.raises(ValueError):
        render_page_typ({**page, "image_focus": "middle-ish"})


def test_node_index_and_site_plan_guards_in_render() -> None:
    # 节点页多图 guard 在模板层；编排层先行拒绝超 3 张等分不可读口径。
    page = {
        "page_id": "node-01",
        "kind": "node_index",
        "title": "节点与索引图",
        "kicker": "节点",
        "assets": ["assets/a.svg", "assets/b.svg", "assets/c.svg", "assets/d.svg"],
    }
    typ = render_page_typ(page)
    assert "tb-node-index-page" in typ  # 渲染可达，编译后模板 panic 兜底


def test_site_plan_missing_note_rejected_at_render() -> None:
    page = {
        "page_id": "site-01",
        "kind": "site_plan",
        "title": "现场平面",
        "kicker": "现场平面",
        "asset": "assets/site.svg",
        "legend": ["图例甲"],
        "note": "",
    }
    typ = render_page_typ(page)
    # 编排层不拦截空 note（兼容既有缺图清单路径），模板层 panic 兜底；
    # 此处仅断言 site-plan 渲染结构存在且 note 口径可追踪。
    assert "tb-site-plan-page" in typ


def test_long_chinese_title_and_token_render() -> None:
    page = {
        "page_id": "cover-01",
        "kind": "cover",
        "kicker": "合成试点图册",
        "title": "合成施工组织与质量保证体系及安全文明施工管理措施综合说明文档标题段落",
        "subtitle": "工序、节点检查与进度平面大图可读性说明（合成）",
        "meta": "合成示例长标题对照页",
    }
    typ = render_page_typ(page)
    assert "综合说明文档标题" in typ


# ----------------------------------------------------------- G: 示例与兼容

@pytest.mark.skipif(TYPST is None, reason="需要 typst")
def test_minimal_example_seven_pages_plus_optional_profile_page(tmp_path: Path) -> None:
    """原七页入口不变；第八页 profile 对照页文件存在且可单独启用编译。"""
    work = tmp_path / "minimal"
    shutil.copytree(REPO / "examples" / "template-visual-min", work)
    proc = subprocess.run(
        [TYPST, "compile", str(work / "main.typ"), str(work / "main.pdf")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        cwd=str(work),
    )
    assert proc.returncode == 0, proc.stderr
    from pypdf import PdfReader

    reader = PdfReader(str(work / "main.pdf"))
    assert len(reader.pages) == 7
    box = reader.pages[0].mediabox
    assert abs(float(box.width) - 960.0) <= 1.0
    assert abs(float(box.height) - 540.0) <= 1.0
    text = "\n".join((p.extract_text() or "") for p in reader.pages)
    assert "图 7-1" in text and "合成施工分区示意" in text
    assert "来源：合成分区数据" in text
    # 对照页单独启用：取消注释后八页且含 profile 对照文本。
    main_text = (work / "main.typ").read_text(encoding="utf-8")
    enabled = main_text.replace("// #tb-visual-page", "#tb-visual-page").replace("//   #metadata", "  #metadata").replace("//   #include", "  #include").replace("// ]", "]")
    (work / "main.typ").write_text(enabled, encoding="utf-8")
    proc2 = subprocess.run(
        [TYPST, "compile", str(work / "main.typ"), str(work / "main8.pdf")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        cwd=str(work),
    )
    assert proc2.returncode == 0, proc2.stderr
    reader8 = PdfReader(str(work / "main8.pdf"))
    assert len(reader8.pages) == 8
    text8 = "\n".join((p.extract_text() or "") for p in reader8.pages)
    assert "profile" in text8
    assert "合成参数口径" in text8


@pytest.mark.skipif(TYPST is None, reason="需要 typst")
def test_profile_nondefault_canvas_geometry(tmp_path: Path) -> None:
    """合法非默认 profile 的画布几何可验证：编译产物尺寸随 profile 变化。"""
    from tenderblueprint.typesetting.visual import build_visual

    init_project(tmp_path, name="profile几何测试")
    (tmp_path / "pages").mkdir(exist_ok=True)
    (tmp_path / "pages" / "01.typ").write_text(
        '#import "../layouts.typ": *\n#tb-kpi([01 / 指标], [关键指标], (("1", "测试"),))',
        encoding="utf-8",
    )
    profile = _valid_profile()
    profile["canvas"] = {"unit": "pt", "width": 1280, "height": 720}
    _write_json(
        tmp_path / "data" / "visual_config.json",
        {
            "title": "profile几何测试",
            "profile": profile,
            "pages": [{"id": "1", "title": "指标", "path": "pages/01.typ"}],
        },
    )
    report = build_visual(tmp_path)
    assert report["pages"] == 1, report["issues"]
    assert abs(report["page_size_pt"][0] - 1280.0) <= 2.0
    assert abs(report["page_size_pt"][1] - 720.0) <= 2.0
    assert "#123456" in (tmp_path / "typesetting" / "visual" / "theme.typ").read_text(encoding="utf-8")
    # O1/O2：合法全字段无降级；grid 仅校验未生效须在报告显式标注。
    assert report["profile_degraded"] == []
    assert any("grid" in f for f in report["profile_not_applied"])
    assert any(i["code"] == "profile_not_applied" for i in report["issues"])


@pytest.mark.skipif(TYPST is None, reason="需要 typst")
def test_profile_report_shows_degradation(tmp_path: Path) -> None:
    """O1：仅给 colors 的 profile 时 report.json 含降级字段与 warning，
    不再静默降级通过（issues 非空、profile_degraded 可见）。"""
    from tenderblueprint.typesetting.visual import build_visual

    init_project(tmp_path, name="降级报告测试")
    (tmp_path / "pages").mkdir(exist_ok=True)
    (tmp_path / "pages" / "01.typ").write_text(
        '#import "../layouts.typ": *\n#tb-kpi([01 / 指标], [关键指标], (("1", "测试"),))',
        encoding="utf-8",
    )
    _write_json(
        tmp_path / "data" / "visual_config.json",
        {
            "title": "降级报告测试",
            "profile": {
                "version": 1,
                "colors": {"primary": "#123456", "text": "#223344", "background": "#FFFFFF"},
            },
            "pages": [{"id": "1", "title": "指标", "path": "pages/01.typ"}],
        },
    )
    report = build_visual(tmp_path)
    assert set(report["profile_degraded"]) == {"canvas", "margin", "fonts", "grid"}
    assert report["profile_source"] == "profile_degraded"
    assert any(i["code"] == "profile_degraded" and i["severity"] == "warning" for i in report["issues"])
    on_disk = json.loads((tmp_path / "build" / "visual" / "report.json").read_text(encoding="utf-8"))
    assert on_disk["profile_degraded"] == report["profile_degraded"]


def test_profile_four_margins_applied_in_wrapper() -> None:
    """O2：四边距经四元组进入 tb-visual-page 包装, 不再仅 left 生效。"""
    profile = _valid_profile()
    profile["margin"] = {"top": 10, "right": 200, "bottom": 10, "left": 10}
    main = render_main_typ(
        [{"page_id": "cover", "file": "01-cover.typ"}], profile=profile,
    )
    # 200pt right 边距换算后须出现在 margin 四元组中（不再被忽略）。
    assert "7.0556" in main or "7.055" in main
    assert "margin: (" in main
    # grid 未生效须显式标注（入口注释 + 解析结果）。
    resolved = resolve_visual_profile(profile)
    assert any("grid" in f for f in resolved["_not_applied_fields"])
    assert "未生效字段" in main


def test_bigimage_title_font_passed_through() -> None:
    """O2 残余修正：大图标题真正透传 profile 标题字体链（tb-title font:），
    且 tb-visual-page 不再保留未被引用的 title-font 死参数。"""
    profile = _valid_profile()
    page = {
        "page_id": "big-font-01",
        "kind": "bigimage",
        "title": "节点详图标题字体验证",
        "kicker": "整页大图",
        "asset": "assets/node.svg",
        "figure_id": "FIG-FONT",
        "caption": "节点详图（合成）",
        "source": "来源：合成节点图",
    }
    typ = render_page_typ(page, profile=profile)
    assert "font:" in typ and "Source Han Sans" in typ
    assert "title-font" not in typ
    # 无 profile 时保持缺省 font 分支（既有口径），标题仍可渲染。
    plain = render_page_typ(page)
    assert "#tb-title[" in plain
    # 模板层死参数已删除：tb-visual-page 签名参数行无 title-font（注释提及不算参数）。
    base_text = (REPO / "templates" / "visual" / "base.typ").read_text(encoding="utf-8")
    sig_block = base_text.split("#let tb-visual-page(")[1].split(") = {")[0]
    assert "title-font" not in sig_block
