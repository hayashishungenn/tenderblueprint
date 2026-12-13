"""S26 按标组稿测试：任意章名/顺序、双模式共用选材绑定、缺口不编造、页码回填。

覆盖 ``distill.compose`` 与 ``distill.catalog_coverage``：请求归一与校验、
条件选材（只用 reusable 非空模块）、互斥 fail-closed、参数绑定 pending、
缺模块/缺图表/仅标题深度的 gap 与强制阻断、两模式块 ID 一致、42 单元
覆盖（4 可用/38 无样本、无空模块凑数）、内容包来源与类型不符拒绝、
示例输出与重生成一致、仓外 Typst 编译与页码回填（含调换章节顺序后
页码重定位，D06）。全部合成数据；无 typst 或无可用字体时仓外编译用例
按既有口径 skip（与 test_s23/test_s24 同一口径）。
"""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.distill.album import load_module_workspace
from tenderblueprint.distill.catalog_coverage import (
    build_catalog_coverage,
    coverage_from_workspace,
    render_coverage_markdown,
)
from tenderblueprint.distill.compose import (
    ComposeError,
    compile_and_backfill,
    compose,
    compose_modules,
    index_typst_metadata,
    normalize_request,
    plan_composition,
)
from tenderblueprint.distill.modules import escape_typst_literal, select_modules
from tenderblueprint.distill.package import build_release

REPO_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_DIR = REPO_ROOT / "examples" / "distill-roof" / "expected"
SAMPLE_DIR = REPO_ROOT / "examples" / "compose-sample"

FORBIDDEN_OLD = ["9号楼", "12号楼", "4mm", "乙厂E400型号", "15天", "7号楼", "50mm"]
ZONE = "合成测试施工区域"

BASE_REQUEST: dict = {
    "request_id": "s26-test-001",
    "synthetic": True,
    "tender": {
        "title": "合成组稿测试技术标",
        "subtitle": "任意章名顺序演示（合成）",
        "bid_mode": "bright",
        "date": "2026年12月（合成）",
        "page_limit": 30,
    },
    # 章名与顺序任意：季节章在前、防水章居中、通病章最后，且标题文案自定义。
    "chapters": [
        {"title": "甲篇·季节响应与记录安排", "req_ids": ["REQ-RAIN"]},
        {"title": "乙篇·防水与成品保护", "req_ids": ["REQ-ROOF", "REQ-PROTECT"]},
        {"title": "丙篇·质量通病防治", "req_ids": ["REQ-DEFECT"]},
    ],
    "conditions": [
        "涉及屋面防水",
        "材料体系为卷材",
        "存在后续交叉作业",
        "要求成品保护",
        "雨季施工条件",
        "存在质量通病检查要求",
    ],
    "parameters": {"zone": ZONE},
    "requirements": [
        {
            "req_id": "REQ-ROOF",
            "text": "屋面防水施工与节点处理，逐处检查封边质量",
            "source_page": 12,
            "mandatory": True,
            "category": "MAND",
            "criterion_id": "CR-ROOF",
            "topics": ["屋面防水"],
            "required_figures": ["屋面节点大样图"],
            "response_depth": "full",
        },
        {
            "req_id": "REQ-PROTECT",
            "text": "成品保护：覆盖封闭、巡查修复与移交归档",
            "source_page": 13,
            "mandatory": True,
            "topics": ["成品保护"],
            "response_depth": "full",
        },
        {
            "req_id": "REQ-DEFECT",
            "text": "质量通病防治与返修复验记录",
            "source_page": 18,
            "mandatory": False,
            "criterion_id": "CR-QUALITY",
            "topics": ["质量通病"],
        },
        {
            "req_id": "REQ-RAIN",
            "text": "雨季施工响应与雨后复查恢复",
            "source_page": 21,
            "mandatory": True,
            "topics": ["雨季施工"],
        },
        {
            "req_id": "REQ-STEEL",
            "text": "钢结构安装与吊装就位检查",
            "source_page": 25,
            "mandatory": True,
            "topics": ["钢结构"],
        },
    ],
    "mode": "both",
}


def _request(**overrides) -> dict:
    req = copy.deepcopy(BASE_REQUEST)
    req.update(overrides)
    return req


def _workspace() -> dict:
    return load_module_workspace(EXPECTED_DIR)


def _compose_tmp(tmp_path, request=None, **kwargs):
    ws = _workspace()
    return compose_modules(request or _request(), ws["modules"], ws["texts_by_module"], tmp_path / "out", **kwargs)


def _typst_font_output() -> str:
    exe = shutil.which("typst")
    if exe is None:
        return ""
    try:
        proc = subprocess.run(
            [exe, "fonts"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60
        )
    except Exception:
        return ""
    return (proc.stdout or "") if proc.returncode == 0 else ""


_FONT_OUTPUT = _typst_font_output()
NEEDS_TYPST_DOC = pytest.mark.skipif(
    shutil.which("typst") is None
    or not any(f in _FONT_OUTPUT for f in ("SimSun", "Noto Serif SC", "Source Han Serif SC"))
    or not any(f in _FONT_OUTPUT for f in ("SimHei", "Noto Sans SC", "Source Han Sans")),
    reason="需要 typst 与至少一组可回退的中文字体（与 test_s23 同一口径）",
)
NEEDS_TYPST_VIS = pytest.mark.skipif(
    shutil.which("typst") is None
    or not any(f in _FONT_OUTPUT for f in ("Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans")),
    reason="需要 typst 与至少一款回退字体（与 test_s24 同一口径）",
)


def _typ_blob(root: Path, sub: str) -> str:
    folder = root / sub
    if not folder.is_dir():
        return ""
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(folder.rglob("*.typ")))


def _coverage(out: Path) -> dict:
    return json.loads((out / "internal" / "coverage.json").read_text(encoding="utf-8"))


def _pdf_info(pdf: Path) -> tuple[int, float, float, str]:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    box = reader.pages[0].mediabox
    text = "\n".join((p.extract_text() or "") for p in reader.pages)
    return len(reader.pages), round(float(box.width), 2), round(float(box.height), 2), text


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text.replace("\u200b", "").replace("“", '"').replace("”", '"'))


# ---------------------------------------------------------------------------
# 请求归一与基本校验
# ---------------------------------------------------------------------------


def test_normalize_aliases_and_duplicate_req_id() -> None:
    req = _request()
    req["requirements"][0]["id"] = req["requirements"][0].pop("req_id")
    normalized = normalize_request(req)
    assert normalized["requirements"][0]["req_id"] == "REQ-ROOF"
    assert normalized["mode"] == "both"

    dup = _request()
    dup["requirements"][1]["req_id"] = "REQ-ROOF"
    with pytest.raises(ComposeError) as excinfo:
        normalize_request(dup)
    assert excinfo.value.code == "request_invalid"

    missing = _request()
    del missing["requirements"][0]["req_id"]
    with pytest.raises(ComposeError) as excinfo:
        normalize_request(missing)
    assert excinfo.value.code == "requirement_invalid"

    bad_mode = _request(mode="ppt")
    with pytest.raises(ComposeError) as excinfo:
        normalize_request(bad_mode)
    assert excinfo.value.code == "mode_invalid"


def test_arbitrary_chapter_titles_and_order() -> None:
    ws = _workspace()
    plan = plan_composition(_request(), ws["modules"], ws["texts_by_module"])
    titles = [c["title"] for c in plan["chapters"]]
    # 指定顺序（含自定义文案）原样保留；未指定章名/文件序号不参与选材逻辑。
    assert titles[:3] == ["甲篇·季节响应与记录安排", "乙篇·防水与成品保护", "丙篇·质量通病防治"]
    assert plan["chapters"][0]["render_blocks"]
    assert plan["chapters"][0]["render_blocks"][0]["qualified_id"] == "seasonal.rainy/b01"
    # 换一种任意标题/顺序应原样生效（顺序决定渲染顺序）。
    req2 = _request()
    req2["chapters"] = [
        {"title": "先讲通病的章", "req_ids": ["REQ-DEFECT"]},
        {"title": "再讲季节的章", "req_ids": ["REQ-RAIN"]},
    ]
    plan2 = plan_composition(req2, ws["modules"], ws["texts_by_module"])
    assert [c["title"] for c in plan2["chapters"][:2]] == ["先讲通病的章", "再讲季节的章"]
    assert plan2["chapters"][0]["render_blocks"][0]["qualified_id"] == "quality.defects/b01"


def test_no_chapter_spec_groups_by_requirement() -> None:
    ws = _workspace()
    req = _request()
    del req["chapters"]
    plan = plan_composition(req, ws["modules"], ws["texts_by_module"])
    rendered_titles = [c["title"] for c in plan["chapters"] if c["render_blocks"]]
    assert rendered_titles  # 无指定目录时按要求/模块分组生成章节
    assert all(c["render_blocks"] for c in plan["chapters"] if c["status"] == "rendered")


# ---------------------------------------------------------------------------
# 选材/绑定两模式一致；缺口不编造；强制阻断；pending
# ---------------------------------------------------------------------------


def test_document_visual_share_selection_binding_and_block_ids(tmp_path) -> None:
    ws = _workspace()
    req = _request()
    selection = select_modules(ws["modules"], req["conditions"])
    result = _compose_tmp(tmp_path, req)
    out = tmp_path / "out"
    assert result["selected"] == selection["selected"] == [
        "roof.waterproof",
        "finish.protection",
        "quality.defects",
        "seasonal.rainy",
    ]

    plan = plan_composition(req, ws["modules"], ws["texts_by_module"])
    doc_blob = _typ_blob(out / "source" / "document", "chapters")
    vis_blob = _typ_blob(out / "source" / "visual", "pages")

    doc_block_ids = set(re.findall(r'#tb-block\("([^"]+)"\)', doc_blob))
    vis_block_ids = set(re.findall(r"内容块：(.+)", vis_blob))
    vis_ids: set[str] = set()
    for chunk in vis_block_ids:
        vis_ids.update(x.strip() for x in chunk.split("、") if x.strip())
    rendered = {
        b["qualified_id"] for c in plan["chapters"] for b in c["render_blocks"]
    }
    assert doc_block_ids == rendered
    assert vis_ids == rendered  # 同一 request 两模式输出块 ID 一致

    # 同一绑定正文两模式都以同一转义形态呈现（图册未重写正文）。
    for qualified, text in result["bound_blocks"].items():
        if qualified in rendered:
            escaped = escape_typst_literal(text)
            assert escaped in doc_blob, qualified
            assert escaped in vis_blob, qualified

    cov = _coverage(out)
    assert {b["qualified_id"] for r in cov["requirements"] for b in r["blocks"]} <= rendered | {
        b["qualified_id"] for r in cov["requirements"] for b in r["blocks"]
    }
    # 相同正文只完整呈现一次：禁止踩踏句只在归属块出现一次（文档 tb-block 计次）。
    protect_count = len(re.findall(r"禁止踩踏、堆物与交叉作业", doc_blob))
    assert protect_count == 1


def test_missing_module_gap_no_fabrication_and_mandatory_blocked(tmp_path) -> None:
    result = _compose_tmp(tmp_path)
    out = tmp_path / "out"
    cov = _coverage(out)
    gaps = json.loads((out / "internal" / "gaps.json").read_text(encoding="utf-8"))["gaps"]
    steel = next(g for g in gaps if g["req_id"] == "REQ-STEEL")
    assert steel["code"] == "no_matching_module"
    assert steel["theme"]
    assert steel["needed_materials"] and steel["next_step"]
    assert steel["mandatory"] is True

    steel_cov = next(r for r in cov["requirements"] if r["req_id"] == "REQ-STEEL")
    assert steel_cov["status"] == "mandatory_gap"
    assert steel_cov["blocks"] == []
    assert steel_cov["complete_response"] is False
    assert cov["complete"] is False and cov["blocked"] is True
    assert cov["summary"]["mandatory_gap_req_ids"] == ["REQ-STEEL"]

    doc_blob = _typ_blob(out / "source" / "document", "chapters")
    vis_blob = _typ_blob(out / "source" / "visual", "pages")
    # 无模块时不编造钢结构正文，也不生成只有标题的空章节。
    assert "钢结构安装时" not in doc_blob and "钢结构安装时" not in vis_blob
    assert "\n= 钢结构" not in doc_blob
    steel_chapter = next(c for c in cov["chapters"] if "REQ-STEEL" in c["req_ids"])
    assert steel_chapter["status"] == "gap" and steel_chapter["blocks"] == []


def test_missing_figure_is_partial_and_blocks_complete(tmp_path) -> None:
    result = _compose_tmp(tmp_path)
    out = tmp_path / "out"
    cov = _coverage(out)
    roof = next(r for r in cov["requirements"] if r["req_id"] == "REQ-ROOF")
    assert roof["status"] == "mandatory_partial"
    assert roof["complete_response"] is False
    assert cov["summary"]["mandatory_partial_req_ids"] == ["REQ-ROOF"]
    gaps = json.loads((out / "internal" / "gaps.json").read_text(encoding="utf-8"))["gaps"]
    fig_gap = next(g for g in gaps if g["req_id"] == "REQ-ROOF")
    assert fig_gap["code"] == "missing_figure" and "屋面节点大样图" in fig_gap["needed_materials"][0]
    doc_blob = _typ_blob(out / "source" / "document", "chapters")
    assert "指定图表待补" in doc_blob and "屋面节点大样图" in doc_blob


def test_complete_when_all_mandatory_responded(tmp_path) -> None:
    req = _request()
    req["requirements"] = [r for r in req["requirements"] if r["req_id"] != "REQ-STEEL"]
    req["requirements"][0].pop("required_figures", None)  # REQ-ROOF 不再缺图
    # S42：必填参数未绑定不得判 content_ready；补齐后再判完整。
    missing = _compose_tmp(tmp_path, req)
    assert missing["complete"] is False
    assert missing["summary"]["required_pending_parameters"] == 3
    assert missing["layers"]["content_ready"] is False
    req["parameters"].update(
        {"thickness_mm": "4", "material_spec": "SBS改性沥青卷材", "rainfall_threshold_mm": "25"}
    )
    result = _compose_tmp(tmp_path, req)
    cov = _coverage(tmp_path / "out")
    assert all(r["status"] == "responded" for r in cov["requirements"])
    assert cov["complete"] is True and cov["blocked"] is False
    assert cov["mandatory_complete"] is True
    assert cov["layers"]["content_ready"] is True
    assert cov["layers"]["release_ready"] is False


def test_title_only_depth_not_counted_as_response(tmp_path) -> None:
    req = _request()
    target = next(r for r in req["requirements"] if r["req_id"] == "REQ-DEFECT")
    target["response_depth"] = "title_only"
    target["mandatory"] = True
    result = _compose_tmp(tmp_path, req)
    cov = _coverage(tmp_path / "out")
    defect = next(r for r in cov["requirements"] if r["req_id"] == "REQ-DEFECT")
    assert defect["status"] == "mandatory_gap" and defect["blocks"] == []
    gaps = json.loads((tmp_path / "out" / "internal" / "gaps.json").read_text(encoding="utf-8"))["gaps"]
    assert any(g["req_id"] == "REQ-DEFECT" and g["code"] == "title_only_depth" for g in gaps)


def test_missing_parameters_pending_no_old_values(tmp_path) -> None:
    result = _compose_tmp(tmp_path)
    out = tmp_path / "out"
    pending = json.loads((out / "internal" / "pending.json").read_text(encoding="utf-8"))["parameters"]
    keys = {p["key"]: p for p in pending}
    assert set(keys) == {"thickness_mm", "material_spec", "rainfall_threshold_mm"}
    assert keys["thickness_mm"]["needed_from"] == "drawing"
    assert keys["thickness_mm"]["blocks"] == ["roof.waterproof/b02"]
    assert "REQ-ROOF" in keys["thickness_mm"]["affected_req_ids"]
    assert keys["rainfall_threshold_mm"]["needed_from"] == "standard"

    doc_blob = _typ_blob(out / "source" / "document", "chapters")
    assert "【待核：防水层厚度】" in doc_blob
    assert f"{ZONE}屋面防水层采用" in doc_blob
    for old in FORBIDDEN_OLD:
        assert old not in doc_blob
    # 内部报告不含本机绝对路径
    for name in ("coverage.json", "pending.json", "gaps.json"):
        text = (out / "internal" / name).read_text(encoding="utf-8")
        assert not re.search(r"[A-Za-z]:[\\/]", text), name
        assert str(tmp_path) not in text


def test_condition_conflict_fail_closed() -> None:
    ws = _workspace()
    req = _request()
    req["conditions"] = req["conditions"] + [
        "质量通病处理条件明确",
        "缺陷处理方式为局部修补",
        "缺陷处理方式为返工重做",
    ]
    with pytest.raises(ComposeError) as excinfo:
        plan_composition(req, ws["modules"], ws["texts_by_module"])
    assert excinfo.value.code == "condition_conflict"


def test_anonymous_bid_mode_hides_tenderer(tmp_path) -> None:
    req = _request(mode="document")
    req["tender"]["bid_mode"] = "anonymous"
    req["tender"]["tenderer"] = "合成投标人甲"
    req["tender"]["title"] = "合成暗标技术标"
    _compose_tmp(tmp_path, req)
    main_typ = (tmp_path / "out" / "source" / "main.typ").read_text(encoding="utf-8")
    assert "anonymous: true" in main_typ
    assert "合成投标人甲" not in main_typ


def test_single_modes_layouts(tmp_path) -> None:
    ws = _workspace()
    doc_req = _request(mode="document")
    doc_req["source"] = {"workspace": str(EXPECTED_DIR)}
    doc_out = tmp_path / "doc-out"
    compose(doc_req, doc_out)
    assert (doc_out / "source" / "main.typ").is_file()
    assert (doc_out / "source" / "chapters").is_dir()

    vis_req = _request(mode="visual")
    vis_out = tmp_path / "vis-out"
    compose_modules(vis_req, ws["modules"], ws["texts_by_module"], vis_out)
    assert (vis_out / "source" / "main.typ").is_file()
    assert (vis_out / "source" / "pages").is_dir()


# ---------------------------------------------------------------------------
# 内容包来源
# ---------------------------------------------------------------------------


def test_package_source_and_kind_mismatch(tmp_path) -> None:
    library = tmp_path / "lib"
    build_release(
        EXPECTED_DIR,
        library,
        "1.0.0",
        package_kind="public_synthetic",
        created_at="2026-12-12T00:00:00Z",
    )
    req = _request(mode="document")
    req["source"] = {"package": str(library), "expected_kind": "public_synthetic"}
    result = compose(req, tmp_path / "pkg-out")
    assert "roof.waterproof" in result["selected"]
    assert result["coverage"]["source"]["package_kind"] == "public_synthetic"
    # 期望私有包却指向公开合成包：fail-closed，禁止样例填充（D10）。
    req_bad = _request(mode="document")
    req_bad["source"] = {"package": str(library), "expected_kind": "private"}
    with pytest.raises(ComposeError) as excinfo:
        compose(req_bad, tmp_path / "pkg-bad-out")
    assert excinfo.value.code == "package_kind_mismatch"


# ---------------------------------------------------------------------------
# 42 类覆盖报告
# ---------------------------------------------------------------------------


def test_catalog_coverage_42_four_available_no_empty_modules() -> None:
    report = coverage_from_workspace(EXPECTED_DIR)
    summary = report["summary"]
    assert report["planned_total"] == 42
    assert summary["planned_units"] == 42
    assert summary["available_units"] == 4
    assert summary["pending_units"] == 0
    assert summary["no_sample_units"] == 38
    assert summary["gap_units"] == 38
    assert summary["unit_availability_rate"] == pytest.approx(4 / 42, abs=1e-4)
    assert summary["categories_with_any_available"] == 3
    assert summary["category_any_rate"] == pytest.approx(3 / 5)
    assert summary["categories_fully_available"] == 0
    assert summary["category_full_rate"] == 0.0

    available_units = [u for u in report["units"] if u["status"] == "available"]
    assert [u["unit"] for u in available_units] == ["屋面防水", "成品保护", "质量通病", "雨季施工"]
    by_category = {c["category"]: c for c in report["categories"]}
    assert (by_category["施工组织"]["available"], by_category["施工组织"]["planned"]) == (0, 8)
    assert (by_category["分部分项"]["available"], by_category["分部分项"]["planned"]) == (2, 10)
    assert (by_category["专业工程"]["available"], by_category["专业工程"]["planned"]) == (0, 8)
    assert (by_category["安全质量环境"]["available"], by_category["安全质量环境"]["planned"]) == (1, 8)
    assert (by_category["季节及应急"]["available"], by_category["季节及应急"]["planned"]) == (1, 8)

    # 分支模块只算支撑、不重复计单元：7 个模块支撑 4 个可用单元。
    assert summary["usable_module_count"] == 7
    assert "roof.waterproof.coating" in summary["supporting_module_ids"]
    # 无空模块凑数：每个可用单元都有正文非空的 reusable 模块。
    modules_by_id = {m["module_id"]: m for m in report["modules"]}
    for unit in available_units:
        assert unit["module_ids"]
        for mid in unit["module_ids"]:
            assert modules_by_id[mid]["status"] == "reusable"
            assert modules_by_id[mid]["block_count"] > 0
    for unit in report["units"]:
        if unit["status"] == "no_sample":
            assert unit["needed_materials"] and unit["next_step"] and unit["gap_reason"]
    md = render_coverage_markdown(report)
    assert "4/42" in md or "0.0952" in md
    assert "D:\\" not in json.dumps(report, ensure_ascii=False)


def test_catalog_coverage_pending_for_non_reusable_or_empty() -> None:
    modules = [
        {"module_id": "fake.earthwork", "version": "1.0.0", "status": "candidate",
         "topics": ["土方"], "blocks": [{"id": "b01"}]},
        {"module_id": "fake.steel", "version": "1.0.0", "status": "reusable",
         "topics": ["钢结构"], "blocks": []},
    ]
    report = build_catalog_coverage(modules)
    by_unit = {u["unit"]: u for u in report["units"]}
    assert by_unit["土方"]["status"] == "pending"
    assert by_unit["钢结构"]["status"] == "pending"  # 空模块不计可用
    assert report["summary"]["available_units"] == 0


# ---------------------------------------------------------------------------
# 示例一致性
# ---------------------------------------------------------------------------


def _load_example_builder():
    path = SAMPLE_DIR / "build_example.py"
    spec = importlib.util.spec_from_file_location("s26_compose_sample", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_example_matches_regeneration(tmp_path) -> None:
    builder = _load_example_builder()
    result = builder.build_example(tmp_path / "regen")
    committed = SAMPLE_DIR / "output"
    for rel in (
        "internal/coverage.json",
        "internal/pending.json",
        "internal/gaps.json",
        "internal/catalog-coverage.json",
        "catalog-coverage.md",
        "source/document/main.typ",
        "source/visual/main.typ",
    ):
        assert (tmp_path / "regen" / rel).read_text(encoding="utf-8") == (
            committed / rel
        ).read_text(encoding="utf-8"), rel
    chapter_files = sorted((committed / "source" / "document" / "chapters").glob("*.typ"))
    assert chapter_files
    blob = "\n".join(p.read_text(encoding="utf-8") for p in chapter_files)
    for old in FORBIDDEN_OLD:
        assert old not in blob
    assert not list(committed.rglob("*.pdf")), "示例只提交源工程与报告，不提交 PDF"
    cov42 = result["catalog42"]["summary"]
    assert cov42["available_units"] == 4 and cov42["no_sample_units"] == 38


# ---------------------------------------------------------------------------
# 仓外编译、页码回填与章节调换重定位（D06）
# ---------------------------------------------------------------------------


@NEEDS_TYPST_DOC
@NEEDS_TYPST_VIS
def test_external_compile_and_page_backfill(tmp_path) -> None:
    out = tmp_path / "out"
    _compose_tmp(tmp_path)
    # 仓外复制编译：整份复制到仓库外临时目录，只需 typst 与系统字体。
    for mode, size in (("document", (595.28, 841.89)), ("visual", (960.0, 540.0))):
        copied = tmp_path / f"external-{mode}"
        shutil.copytree(out / "source" / mode, copied)
        proc = subprocess.run(
            [shutil.which("typst"), "compile", "main.typ"],
            cwd=str(copied),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        assert proc.returncode == 0, proc.stderr
        pages, width, height, text = _pdf_info(copied / "main.pdf")
        assert abs(width - size[0]) < 1.0 and abs(height - size[1]) < 1.0
        flat = _norm(text)
        assert _norm("基层检查时，逐处检查屋面基层的平整度与含水状态") in flat
        assert "待核" in text
        if mode == "document":
            doc_pages = pages
            assert 2 <= doc_pages <= 8
        else:
            vis_pages = pages

    cov = compile_and_backfill(out)
    assert cov["page_basis"] == "compiled_pdf_backfill"
    assert cov["summary"]["page_counts"] == {"document": doc_pages, "visual": vis_pages}
    by_req = {r["req_id"]: r for r in cov["requirements"]}
    assert by_req["REQ-ROOF"]["pages"]["document"]
    assert by_req["REQ-ROOF"]["pages"]["visual"]
    assert by_req["REQ-STEEL"]["pages"] == {"document": [], "visual": []}
    # metadata 索引与文本回填一致（document 块锚点真实存在）。
    meta = index_typst_metadata(out / "source" / "document")
    assert meta["blocks"].get("seasonal.rainy/b01")
    assert meta["blocks"].get("roof.waterproof/b01")


@NEEDS_TYPST_VIS
def test_chapter_reorder_relocates_pages(tmp_path) -> None:
    """D06：调换章节顺序后实际页码重新定位，响应位置仍完整。"""
    ws = _workspace()

    rain_first = [
        {"title": "季节章", "req_ids": ["REQ-RAIN"]},
        {"title": "防水章", "req_ids": ["REQ-ROOF"]},
    ]
    roof_first = list(reversed(rain_first))

    def trimmed(reqs_chapters):
        # 图册逐页一页，章节先后必反映在物理页码上（文字型两章可同页起始，不作此断言）。
        req = _request(mode="visual")
        req["requirements"] = [r for r in req["requirements"] if r["req_id"] in ("REQ-RAIN", "REQ-ROOF")]
        req["chapters"] = reqs_chapters
        return req

    results = {}
    for label, chapters in (("rain-first", rain_first), ("roof-first", roof_first)):
        req = trimmed(chapters)
        out = tmp_path / label
        compose_modules(req, ws["modules"], ws["texts_by_module"], out)
        cov = compile_and_backfill(out)
        results[label] = {r["req_id"]: r for r in cov["requirements"]}

    rain_pages_a = results["rain-first"]["REQ-RAIN"]["pages"]["visual"]
    roof_pages_a = results["rain-first"]["REQ-ROOF"]["pages"]["visual"]
    rain_pages_b = results["roof-first"]["REQ-RAIN"]["pages"]["visual"]
    roof_pages_b = results["roof-first"]["REQ-ROOF"]["pages"]["visual"]
    assert rain_pages_a and roof_pages_a and rain_pages_b and roof_pages_b
    # 季节章在前时其页码在前；调换后两者先后互换（页码为实际回填值）。
    assert min(rain_pages_a) < min(roof_pages_a)
    assert min(roof_pages_b) < min(rain_pages_b)
