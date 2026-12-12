"""S24 图册编排测试：同源选材、条件互斥、缺图诊断、超限拆页与仓外编译。

覆盖 ``distill.album``/``typesetting.album``：同一模块工作区（7 模块）＋
同一合成项目条件同时驱动文字型（``document/`` 章节）与图册型
（``album/``），``block_id`` 绑定正文一致；卷材/涂料与局部修补/返工
互斥、冲突条件 fail-closed；缺图诊断含视图/图位/标注/影响页；超长
标题/超长表/超量文字显式报错或拆页并定位页与组件；进度横道与平面
示意由同一合成数据生成；图册仓外 ``typst compile main.typ`` 校验
16:9 尺寸、页数、关键文本与目录页码。全部合成数据；无 typst 或无可用
中文字体时仓外编译用例按既有口径 skip。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath

import pytest

from tenderblueprint.distill.album import (
    AlbumError,
    build_schedule_report,
    diagnose_figure_aspect,
    load_module_workspace,
    plan_album_pages,
    synthetic_project,
    synthetic_schedule_activities,
    write_album_from_workspace,
    write_album_project,
)
from tenderblueprint.distill.modules import bind_parameters, escape_typst_literal, select_modules
from tenderblueprint.planning.cpm import Activity, Dependency, compute_cpm
from tenderblueprint.typesetting.album import render_document_figure_snippet, render_page_typ

REPO_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_DIR = REPO_ROOT / "examples" / "distill-roof" / "expected"
ALBUM_DIR = REPO_ROOT / "examples" / "distill-roof" / "album"
DOCUMENT_DIR = REPO_ROOT / "examples" / "distill-roof" / "document"

FORBIDDEN = ["9号楼", "12号楼", "4mm", "乙厂E400型号", "15天", "7号楼", "50mm"]
VIS_FONTS = ("Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans")

GOLD_BASE = "基层检查时，逐处检查屋面基层的平整度与含水状态，确认无尖锐凸起、无疏松起砂后方可进行下道工序。"
GOLD_NODE = "节点处理完成后，逐处检查管道根部、变形缝与阴阳角的封边质量，发现翘边时立即揭起修补并复查合格后方可覆盖。"
GOLD_PROTECT = "防水层施工完成后及时设置保护层，保护层达到强度前禁止踩踏、堆物与交叉作业，巡查发现损伤立即标识并安排修复。"
GOLD_COATING_1 = "涂料体系采用涂膜施工，基层处理后分道涂布涂料，胎体增强部位按一布两涂压实，固化后检查涂膜厚度与均匀性。"
GOLD_LOCAL_1 = "缺陷范围局限、基层状态正常且未反复发生时采用局部修补：清除松动部位并按原做法修复，修复边缘顺接处理后逐处检查。"
GOLD_REWORK_1 = "缺陷范围较大、基层状态异常或同类缺陷反复发生时采用返工重做：拆除缺陷部位及周边不牢固部分，重新按原作业条件施工，完成后按发现方法全面复查。"


def _typst_font_output() -> str:
    exe = shutil.which("typst")
    if exe is None:
        return ""
    try:
        proc = subprocess.run([exe, "fonts"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except Exception:
        return ""
    return (proc.stdout or "") if proc.returncode == 0 else ""


_FONT_OUTPUT = _typst_font_output()
NEEDS_TYPST_VIS = pytest.mark.skipif(
    shutil.which("typst") is None or not any(f in _FONT_OUTPUT for f in VIS_FONTS),
    reason="需要 typst 与至少一款回退字体（Source Han Sans/Noto Sans SC/SimHei/DejaVu Sans）",
)


def _workspace() -> dict:
    return load_module_workspace(EXPECTED_DIR)


def _normalized(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _plan_text(plan: dict) -> str:
    parts: list[str] = []
    for page in plan["pages"]:
        parts.append(str(page.get("title") or ""))
        parts.append(str(page.get("note") or ""))
        for key in ("steps", "items", "rows"):
            value = page.get(key)
            if value:
                parts.append(json.dumps(value, ensure_ascii=False))
    return "\n".join(parts)


def _album_pages_text(root: Path) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted((root / "pages").glob("*.typ")))


def _quality_project(treatment: str) -> dict:
    proj = synthetic_project("a")
    proj = dict(proj)
    proj["conditions"] = list(proj["conditions"]) + [
        "存在质量通病检查要求",
        "质量通病处理条件明确",
        f"缺陷处理方式为{treatment}",
    ]
    return proj


# ---------------------------------------------------------------------------
# 同一数据：选材与绑定正文同调文字型
# ---------------------------------------------------------------------------


def test_same_selection_and_bound_texts_as_document() -> None:
    ws = _workspace()
    proj_a = synthetic_project("a")
    selection = select_modules(ws["modules"], proj_a["conditions"])
    plan = plan_album_pages(ws["modules"], ws["texts_by_module"], proj_a)
    assert selection["selected"] == ["roof.waterproof", "finish.protection"]
    assert plan["selected"] == selection["selected"]
    assert plan["selection"]["conflicts"] == []

    by_id = {m["module_id"]: m for m in ws["modules"]}
    doc_joined = "\n".join(
        p.read_text(encoding="utf-8")
        for p in (DOCUMENT_DIR / "chapters").glob("*.typ")
    )
    for mid in plan["selected"]:
        expected = bind_parameters(by_id[mid], ws["texts_by_module"][mid], proj_a["parameters"])["texts"]
        assert plan["bound"][mid] == expected
    # 归属块（图册完整呈现）的绑定正文在文字型章节中以同一转义形态出现
    for block_key in (
        "roof.waterproof/b01",
        "roof.waterproof/b02",
        "roof.waterproof/b03",
        "roof.waterproof/b04",
        "roof.waterproof/b06",
        "finish.protection/b01",
        "finish.protection/b02",
        "finish.protection/b05",
    ):
        mid, bid = block_key.split("/")
        assert escape_typst_literal(plan["bound"][mid][bid]) in doc_joined, block_key
    # 重复保护句只完整呈现一次：归成品保护（来源合并多于屋面），与文字型一致
    assert plan["bound"]["roof.waterproof"]["b05"] == GOLD_PROTECT
    deduped = plan["deduped"][0]
    assert (deduped["module_id"], deduped["block_id"], deduped["owner_module_id"]) == (
        "roof.waterproof",
        "b05",
        "finish.protection",
    )
    assert plan["block_pages"]["finish.protection/b02"] == 7
    assert "roof.waterproof/b05" not in plan["block_pages"]
    # 待核与文字型一致：厚度/材料规格缺失
    assert {p["key"] for p in plan["pending"]} == {"thickness_mm", "material_spec"}


def test_d11_text_escaped_in_visual_pages() -> None:
    ws = _workspace()
    plan = plan_album_pages(ws["modules"], ws["texts_by_module"], synthetic_project("a"))
    record_page = next(p for p in plan["pages"] if p["page_id"].endswith("record-checklist"))
    rendered = render_page_typ(record_page)
    assert "\\#include" in rendered
    assert "\\u{24}" in rendered
    assert "外部说明" in rendered


# ---------------------------------------------------------------------------
# 条件分支互斥与冲突 fail-closed
# ---------------------------------------------------------------------------


def test_coating_branch_excludes_membrane() -> None:
    ws = _workspace()
    proj_b = synthetic_project("b")
    plan_b = plan_album_pages(ws["modules"], ws["texts_by_module"], proj_b)
    assert plan_b["selected"] == ["roof.waterproof.coating", "seasonal.rainy"]
    assert "roof.waterproof" not in plan_b["selected"]
    text_b = _plan_text(plan_b)
    assert GOLD_COATING_1 in text_b
    assert "屋面防水层采用" not in text_b  # 卷材工序句不进入涂料图册

    plan_a = plan_album_pages(ws["modules"], ws["texts_by_module"], synthetic_project("a"))
    assert GOLD_COATING_1 not in _plan_text(plan_a)
    assert "涂料体系采用涂膜施工" not in _album_pages_text(ALBUM_DIR)


@pytest.mark.parametrize(
    ("treatment", "present", "absent"),
    [
        ("局部修补", GOLD_LOCAL_1, GOLD_REWORK_1),
        ("返工重做", GOLD_REWORK_1, GOLD_LOCAL_1),
    ],
)
def test_defect_treatment_branches_exclusive(treatment: str, present: str, absent: str) -> None:
    ws = _workspace()
    plan = plan_album_pages(ws["modules"], ws["texts_by_module"], _quality_project(treatment))
    expected_branch = "quality.defects.local" if treatment == "局部修补" else "quality.defects.rework"
    other_branch = "quality.defects.rework" if treatment == "局部修补" else "quality.defects.local"
    assert expected_branch in plan["selected"] and other_branch not in plan["selected"]
    assert "quality.defects" in plan["selected"]
    text = _plan_text(plan)
    assert present in text
    assert absent not in text


def test_conflicting_material_conditions_fail_closed(tmp_path) -> None:
    ws = _workspace()
    proj = synthetic_project("a")
    proj["conditions"] = ["涉及屋面防水", "材料体系为卷材", "材料体系为涂料", "存在后续交叉作业"]
    with pytest.raises(AlbumError) as excinfo:
        write_album_project(ws["modules"], ws["texts_by_module"], proj, tmp_path / "album")
    assert excinfo.value.code == "condition_conflict"
    conflicts = excinfo.value.details["conflicts"]
    assert conflicts and conflicts[0]["modules"] == ["roof.waterproof", "roof.waterproof.coating"]
    assert "材料体系为卷材" in conflicts[0]["conflicting_conditions"]
    assert "材料体系为涂料" in conflicts[0]["conflicting_conditions"]
    assert not (tmp_path / "album" / "main.typ").exists()


def test_conflicting_defect_conditions_fail_closed() -> None:
    ws = _workspace()
    proj = _quality_project("局部修补")
    proj["conditions"] = list(proj["conditions"]) + ["缺陷处理方式为返工重做"]
    with pytest.raises(AlbumError) as excinfo:
        plan_album_pages(ws["modules"], ws["texts_by_module"], proj)
    assert excinfo.value.code == "condition_conflict"
    assert excinfo.value.details["conflicts"][0]["modules"] == [
        "quality.defects.local",
        "quality.defects.rework",
    ]


# ---------------------------------------------------------------------------
# 缺图诊断、进度共用与图幅诊断
# ---------------------------------------------------------------------------


def test_missing_figure_diagnosis_locates_view_slot_and_pages() -> None:
    ws = _workspace()
    plan = plan_album_pages(ws["modules"], ws["texts_by_module"], synthetic_project("a"))
    node = next(m for m in plan["missing_figures"] if m["figure_id"].startswith("FIG-NODE"))
    assert "节点大样图" in node["view"]
    assert "图位" in node["slot"] or "图位" in node["view"]
    assert "搭接宽度（待图纸核定）" in node["annotations"]
    assert "封边范围" in node["annotations"]
    page_ids = {p["page_id"] for p in plan["pages"]}
    assert set(node["affected_pages"]) <= page_ids
    assert node["affected_pages"] == ["roof-waterproof-process", "roof-waterproof-node-checklist"]
    assert node["status"] == "missing_verified_drawing"
    assert "冒充" in node["note"]
    schematic = plan["schematic_figures"][0]
    assert schematic["status"] == "schematic_pending_dimensions"
    assert "尺寸" in "、".join(schematic["pending_items"])

    process_typ = (ALBUM_DIR / "pages" / "04-roof-waterproof-process.typ").read_text(encoding="utf-8")
    assert "缺图诊断" in process_typ and "不得以示意冒充" in process_typ
    assets = sorted(p.name for p in (ALBUM_DIR / "assets").iterdir())
    assert assets == ["schedule-gantt.svg", "site-schematic.svg"]
    site_svg = (ALBUM_DIR / "assets" / "site-schematic.svg").read_text(encoding="utf-8")
    assert "非施工图" in site_svg and "待核实" in site_svg
    assert "管道根部" not in site_svg  # 节点大样未以示意图冒充落盘


def test_schedule_cpm_shared_between_album_and_document() -> None:
    built = build_schedule_report()
    report = built["report"]
    assert report["project_duration_workdays"] == 8  # 手算 2+1+3+1+1+0
    assert report["critical_activities"] == ["A1", "A2", "A3", "A4", "A5", "A6"]
    acts = [
        Activity(
            id=str(a["id"]),
            duration=int(a["duration"]),
            name=str(a["name"]),
            predecessors=tuple(
                Dependency(predecessor_id=str(d["id"]), type=str(d.get("type") or "FS"), lag=int(d.get("lag_days") or 0))
                for d in a.get("predecessors") or []
            ),
        )
        for a in synthetic_schedule_activities()
    ]
    cpm = compute_cpm(acts)
    assert cpm.project_duration == 8
    for row in report["activities"]:
        assert (row["es"], row["ef"]) == (cpm.activities[row["id"]].es, cpm.activities[row["id"]].ef)
    assert "卷材铺贴施工" in built["svg"] and "合成活动表经 CPM 计算" in built["svg"]
    assert "plans/schedule.json" not in built["svg"]

    ws = _workspace()
    plan = plan_album_pages(ws["modules"], ws["texts_by_module"], synthetic_project("a"))
    shared = next(f for f in plan["shared_figures"] if f["figure_id"] == "FIG-SCHED")
    assert shared["asset"] == "assets/schedule-gantt.svg"
    assert shared["unit"] == "工作日" and "CPM" in shared["source"] and "无日历" in shared["date_basis"]
    snippet = render_document_figure_snippet(
        image_path="../assets/schedule-gantt.svg", caption=shared["caption"], source=shared["source"]
    )
    assert "tb-image-caption" in snippet
    assert "schedule-gantt.svg" in snippet and "总工期 8 工作日" in snippet


def test_figure_aspect_diagnosis() -> None:
    assert diagnose_figure_aspect('<svg viewBox="0 0 1200 300"></svg>') is None
    diag = diagnose_figure_aspect('<svg viewBox="0 0 2000 100"></svg>', page_id="x", component="tb-bigimage")
    assert diag is not None and diag["code"] == "figure_aspect_mismatch"
    assert diag["page_id"] == "x" and "宽高比" in diag["reason"]


# ---------------------------------------------------------------------------
# 超限：报错定位与显式拆页
# ---------------------------------------------------------------------------


def _fake_module(module_id: str, topics: list[str], requires: list[str], texts: dict[str, str]) -> dict:
    blocks = [
        {
            "id": bid,
            "origin": "retained",
            "sources": [{"source_id": "dst-fake", "locator": {}}],
            "locator": {},
            "reason": "合成超限测试块",
        }
        for bid in texts
    ]
    return {
        "module_id": module_id,
        "version": "1.0.0",
        "status": "reusable",
        "topics": topics,
        "requires": requires,
        "excludes": [],
        "parameters": [],
        "blocks": blocks,
        "visual": {"layout": "continuous", "blocks": list(texts)},
        "review": {"status": "draft_checked", "checks": {}, "conflicts": [], "missing_attachments": [], "draft_material_only": True, "note": ""},
        "status_history": [],
    }


def test_long_title_over_limit_locates_cover(tmp_path) -> None:
    ws = _workspace()
    proj = synthetic_project("a")
    proj["title"] = "合成招标甲屋面防水施工组织设计图册超长标题测试页标题"
    assert len(proj["title"]) > 24
    with pytest.raises(AlbumError) as excinfo:
        write_album_project(ws["modules"], ws["texts_by_module"], proj, tmp_path / "album")
    assert excinfo.value.code == "page_over_limit"
    assert excinfo.value.details["page_id"] == "cover"
    assert excinfo.value.details["component"] == "tb-cover"
    assert excinfo.value.details["code"] == "title_too_long"
    assert not (tmp_path / "album" / "main.typ").exists()


def test_long_table_error_then_explicit_split() -> None:
    texts = {
        f"b{i:02d}": f"合成通病{i}多发生在部位{i}，常见原因是原因{i}；预防时预防措施{i}并逐处复查，发现方法为检查方法{i}并记录部位。"
        for i in range(1, 11)
    }
    module = _fake_module("test.longtable", ["质量通病", "质量检查"], ["存在质量通病检查要求"], texts)
    proj = {"tender_id": "synthetic-longtable", "title": "合成超限图册", "subtitle": "合成",
            "chapter_title": "超限测试", "date_label": "2026年12月（合成）",
            "conditions": ["存在质量通病检查要求"], "parameters": {}}
    with pytest.raises(AlbumError) as excinfo:
        plan_album_pages([module], {module["module_id"]: texts}, proj)
    assert excinfo.value.code == "page_over_limit"
    assert excinfo.value.details["code"] == "table_too_many_rows"
    assert excinfo.value.details["component"] == "tb-table-page"
    assert "test-longtable-table" in excinfo.value.details["page_id"]

    plan = plan_album_pages([module], {module["module_id"]: texts}, proj, on_overflow="split")
    table_pages = [p for p in plan["pages"] if p["component"] == "tb-table-page"]
    assert len(table_pages) == 2
    assert table_pages[1]["title"].endswith("（续）")
    assert plan["splits"] and plan["splits"][0]["parts"] == 2
    assert sum(len(p["rows"]) for p in table_pages) == 10


def test_long_checklist_error_split_and_single_block_too_long() -> None:
    texts = {f"b{i:02d}": f"合成保护检查事项{i}逐项核对表面状态并记录结果。" for i in range(1, 10)}
    module = _fake_module("test.longcheck", ["成品保护"], ["要求成品保护", "存在后续交叉作业"], texts)
    proj = {"tender_id": "synthetic-longcheck", "title": "合成超限图册", "subtitle": "合成",
            "chapter_title": "超限测试", "date_label": "2026年12月（合成）",
            "conditions": ["要求成品保护", "存在后续交叉作业"], "parameters": {}}
    with pytest.raises(AlbumError) as excinfo:
        plan_album_pages([module], {module["module_id"]: texts}, proj)
    assert excinfo.value.details["code"] == "checklist_too_many_items"
    assert excinfo.value.details["component"] == "tb-checklist"

    plan = plan_album_pages([module], {module["module_id"]: texts}, proj, on_overflow="split")
    check_pages = [p for p in plan["pages"] if p["component"] == "tb-checklist"]
    assert len(check_pages) == 2 and check_pages[1]["title"].endswith("（续）")

    huge = {"b01": "巡查检查" + "合" * 300 + "。"}
    huge_module = _fake_module("test.hugeblock", ["成品保护"], ["要求成品保护", "存在后续交叉作业"], huge)
    with pytest.raises(AlbumError) as excinfo2:
        plan_album_pages([huge_module], {huge_module["module_id"]: huge}, proj, on_overflow="split")
    assert excinfo2.value.details["code"] == "block_text_too_long"


# ---------------------------------------------------------------------------
# 已提交图册：自包含、副本一致、重生成一致、无旧值与绝对路径
# ---------------------------------------------------------------------------

_REF_RE = re.compile(r'(?:import|include|image|json)\s*\(\s*"([^"]+)"|(?:import|include)\s+"([^"]+)"')


def test_album_refs_stay_inside_album() -> None:
    refs: list[tuple[Path, str]] = []
    for typ in sorted(ALBUM_DIR.rglob("*.typ")):
        for line in typ.read_text(encoding="utf-8").splitlines():
            code = line.split("//", 1)[0]
            for match in _REF_RE.finditer(code):
                # 转义后的历史文本（如 \#include "..."）不是真实引用，跳过
                if "\\" in code[max(0, match.start() - 2):match.start()]:
                    continue
                refs.append((typ, match.group(1) or match.group(2)))
    assert refs, "未发现任何相对引用，扫描方式可能失效"
    root = ALBUM_DIR.resolve()
    for source, target in refs:
        posix = PurePosixPath(target.replace("\\", "/"))
        assert not posix.is_absolute(), f"{source} 引用了绝对路径: {target}"
        assert not re.match(r"^[A-Za-z]:", target), f"{source} 引用了盘符路径: {target}"
        resolved = (source.parent / target).resolve()
        assert resolved.is_relative_to(root), f"{source} 的引用越出图册目录: {target}"
        assert resolved.is_file(), f"{source} 引用的文件不存在: {target}"


def _normalized_bytes(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def test_album_template_copies_and_regeneration(tmp_path) -> None:
    pairs = [
        (ALBUM_DIR / "base.typ", REPO_ROOT / "templates" / "visual" / "base.typ"),
        (ALBUM_DIR / "layouts.typ", REPO_ROOT / "templates" / "visual" / "layouts.typ"),
        (ALBUM_DIR / "theme.typ", REPO_ROOT / "templates" / "visual" / "themes" / "engineering.typ"),
    ]
    for copy_path, template_path in pairs:
        assert _normalized_bytes(copy_path.read_bytes()) == _normalized_bytes(template_path.read_bytes()), copy_path

    out = tmp_path / "album"
    write_album_from_workspace(EXPECTED_DIR, synthetic_project("a"), out)
    committed = sorted(p.relative_to(ALBUM_DIR).as_posix() for p in ALBUM_DIR.rglob("*") if p.is_file())
    regenerated = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    assert committed == regenerated
    for rel in committed:
        assert _normalized_bytes((out / rel).read_bytes()) == _normalized_bytes((ALBUM_DIR / rel).read_bytes()), rel
    assert not (ALBUM_DIR / "main.pdf").exists()


def test_album_no_old_values_or_absolute_paths() -> None:
    # 盘符须在词边界后（引号/空白/括号），避免 http:// 的 p:/ 误报
    abs_re = re.compile(r"(?:^|[\s\"'（(])[A-Za-z]:[\\/]|\\\\[^\s\"']+|/(?:Users|home|private|var/folders)/")
    for path in sorted(ALBUM_DIR.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".typ", ".json", ".md", ".svg"}:
            continue
        text = path.read_text(encoding="utf-8")
        for term in FORBIDDEN:
            assert term not in text, f"{path} 含旧专有值: {term}"
        assert not abs_re.search(text), f"{path} 含绝对路径形文本"


# ---------------------------------------------------------------------------
# 仓外编译：16:9、页数、关键文本与目录页码
# ---------------------------------------------------------------------------


def _compile_outside(tmp_path: Path, source: Path, name: str) -> Path:
    dest = tmp_path / name
    shutil.copytree(source, dest)
    exe = shutil.which("typst")
    assert exe is not None
    proc = subprocess.run([exe, "compile", "main.typ"], cwd=dest, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    assert proc.returncode == 0, f"typst compile 失败（exit {proc.returncode}）:\n{(proc.stderr or '')[:2000]}"
    pdf = dest / "main.pdf"
    assert pdf.is_file()
    return pdf


def _page_texts(pdf: Path) -> list[str]:
    from pypdf import PdfReader

    return [(page.extract_text() or "") for page in PdfReader(str(pdf)).pages]


def _line_ending_with(page_text: str, needle: str, ending: str) -> bool:
    pattern = re.compile(rf"[^\n]*{re.escape(needle)}[^\n]*{re.escape(ending)}\s*$", re.M)
    return pattern.search(page_text) is not None


@NEEDS_TYPST_VIS
def test_album_compiles_outside_repo(tmp_path) -> None:
    report = json.loads((ALBUM_DIR / "album-report.json").read_text(encoding="utf-8"))
    pdf = _compile_outside(tmp_path, ALBUM_DIR, "album-a")
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    assert len(reader.pages) == len(report["pages"]) == 10
    for page in reader.pages:
        box = page.mediabox
        assert abs(float(box.width) - 960.0) <= 1.0
        assert abs(float(box.height) - 540.0) <= 1.0
    pages = _page_texts(pdf)
    expected_by_page = {
        1: ("合成招标甲屋面防水图册",),
        4: ("卷材防水工序拆解", "缺图诊断"),
        5: ("合成招标甲主楼区域屋面防水层采用", "待核"),
        6: ("记录提示", "外部说明"),
        7: ("及时设置保护层", "禁止踩踏"),
        8: ("进度与待核指标",),
        9: ("图7-1", "卷材铺贴施工"),
        10: ("图9-1", "非施工图"),
    }
    for page_no, needles in expected_by_page.items():
        normalized_page = _normalized(pages[page_no - 1])
        for needle in needles:
            assert _normalized(needle) in normalized_page, f"图册第 {page_no} 页未找到: {needle}"
    assert _normalized("8工作日") in _normalized(pages[7])
    # 目录页（第 2 页）页码与实际 PDF 物理页一致（含封面 1、章节 3，其后顺延）
    toc_text = pages[1]
    for entry in report["pages"]:
        if entry["page_id"] == "toc":
            continue
        assert _line_ending_with(toc_text, entry["title"], str(entry["expected_pdf_page"])), entry["title"]
    # 块页映射：归属块正文关键子串出现在报告登记的物理页
    needles = {
        "roof.waterproof/b01": "逐处检查屋面基层的平整度",
        "roof.waterproof/b02": "屋面防水层采用",
        "roof.waterproof/b03": "逐处检查管道根部",
        "roof.waterproof/b04": "防水班组与接收班组共同检查",
        "roof.waterproof/b07": "记录提示",
        "finish.protection/b02": "及时设置保护层",
        "finish.protection/b05": "成品保护巡查记录",
    }
    for block_key, needle in needles.items():
        page_no = report["block_pages"][block_key]
        assert _normalized(needle) in _normalized(pages[page_no - 1]), (block_key, page_no)


@NEEDS_TYPST_VIS
def test_album_b_compiles_outside_repo(tmp_path) -> None:
    out = tmp_path / "album-b"
    report = write_album_from_workspace(EXPECTED_DIR, synthetic_project("b"), out)
    assert report["selected"] == ["roof.waterproof.coating", "seasonal.rainy"]
    pdf = _compile_outside(tmp_path, out, "album-b-copy")
    pages = _page_texts(pdf)
    assert len(pages) == len(report["pages"]) == 9
    joined = _normalized("\n".join(pages))
    assert _normalized("涂料涂膜工序拆解") in joined
    assert _normalized("雨季停工降雨量阈值") in joined  # 待核标记，无旧阈值数值
    assert _normalized("屋面防水层采用") not in joined  # 卷材工序句不进入乙图册
