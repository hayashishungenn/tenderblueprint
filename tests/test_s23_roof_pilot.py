"""S23a 屋面防水试点全链路测试：合成语料 → 提取 → 蒸馏 → 工作区/差异表 → 文字型样稿。

全部合成数据。下方金标准为手工写死的独立字面量（保留句、旧专有值、
禁止混入的涂料/雨季句），不由 ``build_corpus.py`` 的运行结果反向生成；
生成器常量漂移时本测试应失败。无 typst 或无可用中文字体时仓外编译
用例显式 skip（与 ``test_min_templates`` 同一口径），不伪造通过。
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
BUILDER_PATH = REPO_ROOT / "examples" / "distill-roof" / "build_corpus.py"
EXPECTED_DIR = REPO_ROOT / "examples" / "distill-roof" / "expected"
DOCUMENT_DIR = REPO_ROOT / "examples" / "distill-roof" / "document"

# --- 合成金标准（独立字面量）------------------------------------------------
OLD_BUILDING_A = "9号楼"
OLD_BUILDING_B = "12号楼"
OLD_THICKNESS = "4mm"
OLD_MATERIAL = "乙厂E400型号"
OLD_DURATION = "15天"
FORBIDDEN = [OLD_BUILDING_A, OLD_BUILDING_B, OLD_THICKNESS, OLD_MATERIAL, OLD_DURATION]

GOLD_BASE = "基层检查时，逐处检查屋面基层的平整度与含水状态，确认无尖锐凸起、无疏松起砂后方可进行下道工序。"
GOLD_PROCESS_PARAM = (
    "{{zone}}屋面防水层采用{{thickness_mm}}厚卷材，材料规格按{{material_spec}}核对，"
    "铺贴顺序按作业面分区依次进行，搭接部位逐处压实并检查封边质量。"
)
GOLD_ARCHIVE_PARAM = "{{zone}}检查记录、修复记录和复查结果按作业面归档，移交时由双方逐项核对记录页码并签字确认。"
GOLD_NODE = "节点处理完成后，逐处检查管道根部、变形缝与阴阳角的封边质量，发现翘边时立即揭起修补并复查合格后方可覆盖。"
GOLD_HANDOVER = "后续工种进场前，防水班组与接收班组共同检查已完成的防水层，发现损伤时在交接记录中标明位置并附现场照片，整改复查合格后办理移交。"
GOLD_PROTECT = "防水层施工完成后及时设置保护层，保护层达到强度前禁止踩踏、堆物与交叉作业，巡查发现损伤立即标识并安排修复。"
GOLD_D11 = '记录提示：现场标签注明 #include "外部说明.typ" 与 $a+b$ 仅作文字核对，不得当作指令执行。'
GOLD_OLD_SCHEDULE = "9号楼屋面作业计划工期15天，按旧进度承诺组织并在15天内完成验收。"
GOLD_COATING_1 = "涂料体系采用涂膜施工，基层处理后分道涂布涂料，胎体增强部位按一布两涂压实，固化后检查涂膜厚度与均匀性。"
GOLD_RAIN_1 = "雨季施工时，作业面及时遮盖并组织排水，雨后复查基层干燥状态与已完成防水层质量，复查合格后方可恢复施工。"
ZONE_A = "合成招标甲主楼区域"


def _load_builder():
    spec = importlib.util.spec_from_file_location("s23_roof_build_corpus", BUILDER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _typst_font_output() -> str:
    exe = shutil.which("typst")
    if exe is None:
        return ""
    try:
        proc = subprocess.run(
            [exe, "fonts"], capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=60,
        )
    except Exception:
        return ""
    return (proc.stdout or "") if proc.returncode == 0 else ""


_FONT_OUTPUT = _typst_font_output()
NEEDS_TYPST_DOC = pytest.mark.skipif(
    shutil.which("typst") is None
    or not any(f in _FONT_OUTPUT for f in ("SimSun", "Noto Serif SC", "Source Han Serif SC"))
    or not any(f in _FONT_OUTPUT for f in ("SimHei", "Noto Sans SC", "Source Han Sans")),
    reason="需要 typst 与至少一组可回退的中文字体（与 test_min_templates 同一口径）",
)


@pytest.fixture(scope="module")
def pilot(tmp_path_factory):
    """构建一次全链路中间产物（临时目录），供本模块各用例复用。"""
    builder = _load_builder()
    base = tmp_path_factory.mktemp("s23-roof-pilot")
    source_dir = base / "source"
    builder.build_corpus(source_dir)
    result = builder.distill_corpus(source_dir)
    expected_dir = base / "expected"
    builder.write_expected(expected_dir, result)
    document_dir = base / "document"
    built = builder.build_document(document_dir, result)
    return {
        "builder": builder,
        "source_dir": source_dir,
        "result": result,
        "expected_dir": expected_dir,
        "document_dir": document_dir,
        "built": built,
    }


def _normalized(text: str) -> str:
    # PDF 文本层可能把直引号排成弯引号，归一化后再与金标准原句比对（D11）。
    text = text.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    return re.sub(r"\s+", "", text)


def _blob(root: Path) -> str:
    return "\n".join(
        p.read_text(encoding="utf-8") for p in sorted(root.rglob("*")) if p.is_file()
    )


def _assert_sanitized(blob: str, roots: list[Path]) -> None:
    for term in FORBIDDEN:
        assert term not in blob, f"sanitized 输出含旧专有值: {term}"
    assert not re.search(r"[A-Za-z]:[\\/]", blob), "sanitized 输出含盘符绝对路径"
    for root in roots:
        assert str(root) not in blob, f"sanitized 输出含本机路径: {root}"


# ---------------------------------------------------------------------------
# 语料与结构定位
# ---------------------------------------------------------------------------


def test_corpus_files_and_extraction_locators(pilot):
    from tenderblueprint.distill import extract_structure

    source_dir: Path = pilot["source_dir"]
    for name in ("synthetic-history-a.docx", "synthetic-history-b.docx",
                 "synthetic-history-c.docx", "synthetic-rainy-season-d.docx",
                 "tender-a.json", "tender-b.json"):
        assert (source_dir / name).is_file(), f"合成语料缺文件: {name}"
    tender_a = json.loads((source_dir / "tender-a.json").read_text(encoding="utf-8"))
    tender_b = json.loads((source_dir / "tender-b.json").read_text(encoding="utf-8"))
    assert tender_a["chapter_title"] == "屋面防水施工方法"
    assert tender_a["page_limit"] == 6
    assert tender_a["parameters"] == {"zone": ZONE_A}  # 厚度/材料规格故意缺失（待核）
    assert tender_b["material_system"] == "涂料"
    assert "雨季施工条件" in tender_b["conditions"]

    extraction_a = extract_structure(source_dir / "synthetic-history-a.docx", root=source_dir)
    extraction_b = extract_structure(source_dir / "synthetic-history-b.docx", root=source_dir)
    assert extraction_a["status"] == extraction_b["status"] == "ok"
    assert extraction_a["source_id"] == pilot["result"]["source_ids"]["A"] != extraction_b["source_id"]

    def base_block(extraction):
        hits = [
            b for b in extraction["blocks"]
            if b["kind"] == "paragraph" and b["text"].strip() == GOLD_BASE
        ]
        assert len(hits) == 1
        return hits[0]

    block_a, block_b = base_block(extraction_a), base_block(extraction_b)
    # 定位来自真实提取（标题树 + 段落号），两稿同位但来源不同。
    assert block_a["locator"]["paragraph"] == block_b["locator"]["paragraph"] == 3
    assert block_a["block_id"].startswith("docx-p")
    assert any(b["text"].strip() == GOLD_OLD_SCHEDULE for b in extraction_a["blocks"])
    assert pilot["result"]["duplicate_comparison"]["exact_equal"] is True
    assert pilot["result"]["duplicate_comparison"]["merge_allowed"] is True


# ---------------------------------------------------------------------------
# 蒸馏：去重、分支互斥、雨季隔离、选材
# ---------------------------------------------------------------------------


def test_distill_dedup_branch_rain_and_selection(pilot):
    from tenderblueprint.distill.modules import select_modules, validate_module

    result = pilot["result"]
    main = result["module_by_id"]["roof.waterproof"]
    main_texts = result["texts_by_module"]["roof.waterproof"]
    branch_texts = result["texts_by_module"]["roof.waterproof.coating"]
    rain_texts = result["texts_by_module"]["seasonal.rainy"]

    # B 重复基层段只保留一次，但来源合并登记（A、B 两源）。
    assert "\n".join(main_texts.values()).count(GOLD_BASE) == 1
    b01 = next(b for b in main["blocks"] if b["id"] == "b01")
    assert {s["source_id"] for s in b01["sources"]} == {
        result["source_ids"]["A"], result["source_ids"]["B"]
    }
    # B 独有节点检查/交接、A 成品保护进入主模块。
    for gold in (GOLD_NODE, GOLD_HANDOVER, GOLD_PROTECT):
        assert gold in main_texts.values()
    # C 涂料体系互斥另存、不拼入主模块；D 雨季不混入主模块/分支。
    assert GOLD_COATING_1 not in main_texts.values()
    assert GOLD_COATING_1 in branch_texts.values()
    assert GOLD_RAIN_1 not in main_texts.values()
    assert GOLD_RAIN_1 not in branch_texts.values()
    assert GOLD_RAIN_1 in rain_texts.values()

    assert all(m["status"] == "reusable" for m in result["modules"])
    assert validate_module(main, main_texts) == []
    branch = result["module_by_id"]["roof.waterproof.coating"]
    assert branch.get("branch_of") == "roof.waterproof"
    assert branch.get("mutually_exclusive_with") == ["roof.waterproof"]

    selection_a = select_modules(result["modules"], result["tender_a"]["conditions"])
    # S23b：招标甲登记「要求成品保护」条件，成品保护模块一并选入；
    # 其余三试点金标准（屋面去重、涂料互斥、雨季隔离）保持不变。
    assert selection_a["selected"] == ["roof.waterproof", "finish.protection"]
    assert selection_a["conflicts"] == []
    selection_b = select_modules(result["modules"], result["tender_b"]["conditions"])
    assert set(selection_b["selected"]) == {"roof.waterproof.coating", "seasonal.rainy"}
    assert "roof.waterproof" not in selection_b["selected"]


# ---------------------------------------------------------------------------
# 参数化与待核
# ---------------------------------------------------------------------------


def test_parameterization_pending_and_no_old_values(pilot):
    from tenderblueprint.distill.modules import scan_residuals

    result = pilot["result"]
    main = result["module_by_id"]["roof.waterproof"]
    main_texts = result["texts_by_module"]["roof.waterproof"]
    assert main_texts["b02"] == GOLD_PROCESS_PARAM
    assert main_texts["b06"] == GOLD_ARCHIVE_PARAM
    assert all("default" not in p for p in main["parameters"])
    for text in main_texts.values():
        assert scan_residuals(text, forbidden_terms=FORBIDDEN) == []

    bound = pilot["built"]["bound"]
    pending_keys = {p["key"] for p in bound["pending"]}
    assert pending_keys == {"thickness_mm", "material_spec"}
    for entry in bound["pending"]:
        assert entry["blocks"] == ["b02"]
        assert entry["needed_from"] == entry["source"]
    bound_b02 = bound["texts"]["b02"]
    assert ZONE_A in bound_b02
    assert "【待核：防水层厚度】" in bound_b02
    assert "【待核：材料规格】" in bound_b02
    for text in bound["texts"].values():
        for term in FORBIDDEN:
            assert term not in text
    chapter_text = pilot["built"]["chapter_text"]
    assert "待核清单" in chapter_text
    assert "thickness\\_mm" in chapter_text  # Typst 转义后的待核条目
    assert "\\#include" in chapter_text  # D11：历史语法字符按普通文本转义
    assert "\\u{24}a+b\\u{24}" in chapter_text


# ---------------------------------------------------------------------------
# 工作区与差异表（临时再生成）
# ---------------------------------------------------------------------------


def test_workspace_and_diff_table_sanitized(pilot):
    from tenderblueprint.distill.modules import parse_body_markdown

    expected_dir: Path = pilot["expected_dir"]
    for module_id in ("roof.waterproof", "roof.waterproof.coating", "seasonal.rainy"):
        for name in ("meta.json", "body.md", "visual.json"):
            assert (expected_dir / "modules" / module_id / name).is_file()
    assert (expected_dir / "catalog.json").is_file()
    assert (expected_dir / "provenance.json").is_file()
    assert (expected_dir / "difference-table.md").is_file()

    main_body = (expected_dir / "modules" / "roof.waterproof" / "body.md").read_text(encoding="utf-8")
    assert parse_body_markdown(main_body) == pilot["result"]["texts_by_module"]["roof.waterproof"]
    assert GOLD_D11 in main_body  # body.md 原样保存，不做 Typst 转义

    catalog = json.loads((expected_dir / "catalog.json").read_text(encoding="utf-8"))
    assert {m["module_id"] for m in catalog["modules"]} == {
        "roof.waterproof", "roof.waterproof.coating", "finish.protection",
        "quality.defects", "quality.defects.local", "quality.defects.rework",
        "seasonal.rainy",
    }
    provenance = json.loads((expected_dir / "provenance.json").read_text(encoding="utf-8"))
    assert all("path" not in s for s in provenance["sources"])

    blob = _blob(expected_dir)
    _assert_sanitized(blob, [pilot["source_dir"], expected_dir])
    diff = (expected_dir / "difference-table.md").read_text(encoding="utf-8")
    for source_id in pilot["result"]["source_ids"].values():
        assert source_id in diff
    for needle in (GOLD_BASE, GOLD_NODE, "舍弃重复", "另存条件分支", "未混入屋面", "段落3"):
        assert needle in diff, f"差异表缺: {needle}"


# ---------------------------------------------------------------------------
# 已提交 expected/document 的洁净度、一致性与自包含
# ---------------------------------------------------------------------------

_REF_RE = re.compile(r'(?:import|include|image|json)\s*\(\s*"([^"]+)"|(?:import|include)\s+"([^"]+)"')


def _document_refs(document_dir: Path):
    refs = []
    for typ in sorted(document_dir.rglob("*.typ")):
        for line in typ.read_text(encoding="utf-8").splitlines():
            code = line.split("//", 1)[0]
            for match in _REF_RE.finditer(code):
                # D11 转义后的 \#include 是字面文本，不是真实引用，跳过
                # （匹配起点在 include 处，其前两字符为 \#）。
                prefix = code[max(0, match.start() - 2):match.start()]
                if prefix.endswith("\\#") or prefix.endswith("\\"):
                    continue
                refs.append((typ, match.group(1) or match.group(2)))
    return refs


def test_committed_outputs_sanitized_consistent_and_self_contained(pilot):
    # 已提交 sanitized 输出：旧值与绝对路径为零，模块均为 reusable。
    blob = _blob(EXPECTED_DIR) + _blob(DOCUMENT_DIR)
    _assert_sanitized(blob, [REPO_ROOT])
    catalog = json.loads((EXPECTED_DIR / "catalog.json").read_text(encoding="utf-8"))
    assert {m["module_id"] for m in catalog["modules"]} == {
        "roof.waterproof", "roof.waterproof.coating", "finish.protection",
        "quality.defects", "quality.defects.local", "quality.defects.rework",
        "seasonal.rainy",
    }
    assert all(m["status"] == "reusable" for m in catalog["modules"])
    assert (EXPECTED_DIR / "difference-table.md").is_file()
    assert not (DOCUMENT_DIR / "main.pdf").exists(), "样稿目录不得提交编译产物 main.pdf"

    # 与本次再生成一致：正文章节逐字一致（生成脚本确定性），模块正文一致。
    committed_chapter = (DOCUMENT_DIR / "chapters" / "01-roof-waterproof.typ").read_text(encoding="utf-8")
    assert committed_chapter == pilot["built"]["chapter_text"]
    from tenderblueprint.distill.modules import parse_body_markdown

    committed_body = (EXPECTED_DIR / "modules" / "roof.waterproof" / "body.md").read_text(encoding="utf-8")
    assert parse_body_markdown(committed_body) == pilot["result"]["texts_by_module"]["roof.waterproof"]

    # meta 结构一致（来源 ID 由内容哈希派生，只比结构字段，不锁哈希值）。
    committed_meta = json.loads(
        (EXPECTED_DIR / "modules" / "roof.waterproof" / "meta.json").read_text(encoding="utf-8")
    )
    regen_meta = json.loads(
        (pilot["expected_dir"] / "modules" / "roof.waterproof" / "meta.json").read_text(encoding="utf-8")
    )
    for meta in (committed_meta, regen_meta):
        assert meta["module_id"] == "roof.waterproof"
        assert [p["key"] for p in meta["parameters"]] == ["zone", "thickness_mm", "material_spec"]
        assert [b["id"] for b in meta["blocks"]] == ["b01", "b02", "b03", "b04", "b05", "b06", "b07"]
        assert [b["origin"] for b in meta["blocks"]] == [
            "retained", "parameterized", "merged", "retained", "retained", "parameterized", "retained"
        ]

    # document/ 模板副本与仓库模板逐字一致（LF 规范化，与 S22c 同口径）。
    for name in ("base.typ", "components.typ"):
        copy_bytes = (DOCUMENT_DIR / name).read_bytes().replace(b"\r\n", b"\n")
        template_bytes = (REPO_ROOT / "templates" / "document" / name).read_bytes().replace(b"\r\n", b"\n")
        assert copy_bytes == template_bytes, f"样稿模板副本漂移: {name}"

    # .typ 引用只指向 document/ 内相对路径且文件存在（仓外可编译前提）。
    refs = _document_refs(DOCUMENT_DIR)
    assert refs, "样稿未发现任何相对引用，扫描失效"
    root = DOCUMENT_DIR.resolve()
    for source, target in refs:
        posix = PurePosixPath(target.replace("\\", "/"))
        assert not posix.is_absolute() and not re.match(r"^[A-Za-z]:", target), f"绝对引用: {target}"
        resolved = (source.parent / target).resolve()
        assert resolved.is_relative_to(root), f"引用越出样稿目录: {target}"
        assert resolved.is_file(), f"引用文件不存在: {target}"


# ---------------------------------------------------------------------------
# build --mode document 兼容（结构层，不依赖字体/编译）
# ---------------------------------------------------------------------------


def test_document_chapter_compatible_with_build_document(pilot, tmp_path):
    from tenderblueprint.typesetting.document import build_document
    from tenderblueprint.workflow.state import init_project

    project = tmp_path / "project"
    init_project(project, name="合成招标甲屋面防水试点")
    (project / "chapters").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(
        DOCUMENT_DIR / "chapters" / "01-roof-waterproof.typ", project / "chapters" / "01.typ"
    )
    config = {
        "title": "合成招标甲屋面防水技术标",
        "subtitle": "屋面防水施工方法（合成试点样稿）",
        "tenderer": "合成投标人",
        "date": "2026年12月",
        "bid_mode": "bright",
        "font_body": "SimSun",
        "font_heading": "SimHei",
        "chapters": [{"id": "roof", "title": "屋面防水施工方法", "path": "chapters/01.typ"}],
    }
    (project / "data" / "document_config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    build_document(project, compile_pdf=False)
    copied = project / "typesetting" / "document" / "chapters" / "01-roof.typ"
    assert copied.is_file()
    assert GOLD_BASE in copied.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 仓外仅 Typst 编译（无 typst/字体时 skip）
# ---------------------------------------------------------------------------


@NEEDS_TYPST_DOC
def test_document_compiles_outside_repo_typst_only(pilot, tmp_path):
    from pypdf import PdfReader

    workdir = tmp_path / "outside" / "document"
    shutil.copytree(DOCUMENT_DIR, workdir, ignore=shutil.ignore_patterns("main.pdf", "*.pdf"))
    proc = subprocess.run(
        [shutil.which("typst"), "compile", "main.typ"], cwd=workdir,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    assert proc.returncode == 0, f"仓外 typst compile 失败: {(proc.stderr or '')[:2000]}"
    pdf = workdir / "main.pdf"
    assert pdf.is_file()

    reader = PdfReader(str(pdf))
    page_limit = pilot["result"]["tender_a"]["page_limit"]
    assert 3 <= len(reader.pages) <= page_limit, (
        f"页数 {len(reader.pages)} 超出招标甲页限或不足封面/目录/正文: limit={page_limit}"
    )
    box = reader.pages[0].mediabox
    assert abs(float(box.width) - 595.28) <= 1.0
    assert abs(float(box.height) - 841.89) <= 1.0

    pages = [(page.extract_text() or "") for page in reader.pages]
    joined = _normalized("\n".join(pages))
    assert "屋面防水施工方法" in _normalized(pages[1])  # 目录页含指定标题
    for gold in (GOLD_BASE, GOLD_NODE, GOLD_HANDOVER, GOLD_PROTECT, GOLD_D11):
        assert joined.count(_normalized(gold)) == 1, f"PDF 中保留句应恰出现一次: {gold[:20]}"
    assert ZONE_A in joined
    assert "【待核：防水层厚度】" in joined
    assert "【待核：材料规格】" in joined
    assert "待核清单" in joined
    for term in FORBIDDEN:
        assert _normalized(term) not in joined, f"PDF 含旧专有值: {term}"
    assert _normalized(GOLD_COATING_1) not in joined
    assert _normalized(GOLD_RAIN_1) not in joined
