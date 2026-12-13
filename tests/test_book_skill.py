"""S31 书籍卡片按招标调用测试：全部合成卡与合成招标，不含真实书籍内容。

覆盖：资料齐备首例双模式同块同文与仓外 Typst 编译（A4/16:9）、去材料停绑
并返回图纸核对问题、改地下室外墙两模式同步退出、矛盾节点详图进内部冲突
表、缺卡 gap、证据离线不伪造回看、来源撤销、私有包资产白名单/哈希/泄漏、
回退恢复、公开合成包资产拒绝。无 typst 或无可用中文字体时编译用例 skip。
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.distill.book_contracts import block_id
from tenderblueprint.distill.book_cards import (
    BookCardError,
    card_to_module,
    find_cards_by_source,
    make_card,
    make_evidence,
    make_variable,
    reusable_blockers,
    revoke_source,
    standard_check_record,
    transition_card,
)
from tenderblueprint.distill.book_skill import (
    BookSkillError,
    build_book_package,
    load_cards_from_source,
    plan_book_skill,
    rollback_book_package,
    sha256_hex,
    validate_book_assets,
    write_book_skill_project,
)

from book_fixtures import synthetic_books

BOOKS = synthetic_books()
BY_ROOT = {book["root"]: book for book in BOOKS}
VIS_FONTS = ("Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans")
DOC_FONTS = ("SimSun", "Noto Serif SC", "Source Han Serif SC", "DejaVu Serif")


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
NEEDS_TYPST = pytest.mark.skipif(
    shutil.which("typst") is None
    or not any(f in _FONT_OUTPUT for f in VIS_FONTS)
    or not any(f in _FONT_OUTPUT for f in DOC_FONTS),
    reason="需要 typst 与可用中文字体（图册/文字型回退列表至少各一款）",
)

_VERIFIED_STANDARD = standard_check_record(
    standard_no="GB50345（合成待核示例号）",
    version="合成版",
    clause="合成条款",
    effective_date="2020-01-01",
    abolished=False,
    verified_on="2026-12-13",
    source_url="https://example.invalid/synthetic-standard",
    status="verified",
)


def _evidence(root: str, page: int, ordinal: int, text: str, *, figure_ref: str = "", chapter: str = "合成章节") -> dict:
    source_id = BY_ROOT[root]["source_id"]
    return make_evidence(
        source_id=source_id,
        block_id=block_id(source_id, page, ordinal),
        edition="合成版次A",
        region={"page": page, "ordinal": ordinal},
        original_value=text,
        permission="private_reference_only",
        chapter=chapter,
        figure_ref=figure_ref,
        standard_check=copy.deepcopy(_VERIFIED_STANDARD),
    )


def _reusable(**kwargs) -> dict:
    card = make_card(
        kwargs.pop("capability_id"),
        review={
            "status": "reviewed",
            "reviewer": "合成复核员（测试注入，非真实人员）",
            "reviewed_at": "2026-12-13",
            "conflicts": [],
        },
        **kwargs,
    )
    pending = transition_card(card, "pending", reason="合成送审（测试注入）")
    reusable = transition_card(pending, "reusable", reason="合成复核通过（测试注入）")
    assert reusable["status"] == "reusable"
    return reusable


def _roof_card(body_b01: str | None = None) -> dict:
    ev1 = _evidence("b01", 1, 1, "屋面防水基层应平整、干燥，阴阳角做成圆弧。")
    ev2 = _evidence("b01", 2, 1, "图 1 屋面穿出管节点做法", figure_ref="图 1")
    ev3 = _evidence("b03", 1, 1, "雨后应检查基层含水率，合格后方可施工。")
    return _reusable(
        capability_id="book.roof.penetration",
        terms={"canonical": "防水层", "aliases": ["油毡层（书内旧称，仅检索别名）"]},
        discipline="建筑工程",
        division="屋面防水",
        location="屋面穿出构件",
        process="屋面防水细部施工",
        plan_types=["施工组织设计"],
        triggers=["屋面穿出构件防水节点", "说明屋面防水细部做法及质量控制"],
        requires=["涉及屋面防水", "材料体系已确定", "节点详图已提供"],
        excludes=["仅地下室外墙", "材料体系未定", "节点详图未提供"],
        missing_questions=["材料体系是什么？", "图纸中节点详图编号是什么？"],
        variables=[
            make_variable("material_spec", label="材料体系规格", type="text", source="tender", layer="project_binding"),
            make_variable("additional_layer_width", label="附加层宽度依据", type="text", source="drawing", layer="project_binding"),
        ],
        predecessors=["基层验收合格"],
        interfaces=["与主体结构预埋交接", "与屋面后续专业交接"],
        body_blocks=[
            {
                "id": "b01", "category": "selection", "order": 1, "sources": [ev1["block_id"]],
                "text": body_b01 or "适用范围：本卡适用于屋面防水细部做法，材料体系为{{material_spec}}，构造层次与节点做法以项目图纸为准，未经图纸核对不得套用其他体系参数。",
            },
            {
                "id": "b02", "category": "process", "order": 2, "sources": [ev3["block_id"]],
                "text": "准备与交接：基层验收合格后与主体结构预埋专业交接，核对穿出构件位置与收头做法，交接记录归档后方可进入下道工序。",
            },
            {
                "id": "b03", "category": "process", "order": 3, "sources": [ev2["block_id"]],
                "text": "工序：基层处理、附加层施工、防水层铺贴、收头密封封边顺序不得颠倒，附加层宽度按{{additional_layer_width}}执行并与节点详图逐项核对。",
            },
            {
                "id": "b04", "category": "inspection_correction", "order": 4, "sources": [ev2["block_id"]],
                "text": "检查：逐处检查管道根部、变形缝与阴阳角的封边质量，发现翘边立即揭起修补，修补后复查合格方可覆盖。",
            },
            {
                "id": "b05", "category": "process", "order": 5, "sources": [ev1["block_id"]],
                "text": "成品保护：防水层施工完成后及时设置保护层，保护层达到要求前禁止踩踏与交叉作业，巡查发现损伤立即标识隔离并修复复查。",
            },
        ],
        checks=["逐处检查封边与收头固定状态"],
        failures=["收头翘边以覆盖代替复查"],
        corrective_actions=["揭起修补后复查合格再覆盖"],
        records=["节点检查记录绑定证据块 ID 与物理页"],
        visual_intent="原创节点示意（非施工详图，尺寸待图纸核定）",
        evidence=[ev1, ev2, ev3],
    )


def _interface_card() -> dict:
    ev1 = _evidence("b02", 2, 1, "附加层宽度按设计要求，不得小于规范限值。")
    ev2 = _evidence("b04", 2, 1, "检查项目 | 控制要求 | 检查方法")
    return _reusable(
        capability_id="book.roof.interface",
        terms={"canonical": "防水收头", "aliases": []},
        discipline="建筑工程",
        division="屋面防水",
        location="屋面",
        process="设计接口核对",
        plan_types=["施工组织设计"],
        triggers=["屋面防水专业接口", "设计接口核对"],
        requires=["涉及屋面防水", "存在专业交接", "材料体系已确定"],
        excludes=["仅地下室外墙"],
        missing_questions=["预留预埋与防水收头由哪个专业负责？"],
        predecessors=["主体结构预埋完成"],
        interfaces=["与主体结构预埋交接", "与屋面面层专业交接"],
        body_blocks=[
            {
                "id": "b01", "category": "interface", "order": 1, "sources": [ev1["block_id"]],
                "text": "专业接口：屋面穿出构件的预留预埋、防水收头与后续面层施工须由责任专业交接确认，接口位置与图纸不一致时列澄清项，不自行变更构造。",
            },
            {
                "id": "b02", "category": "inspection_correction", "order": 2, "sources": [ev2["block_id"]],
                "text": "接口检查：逐处核对预留孔洞位置、防水附加层范围与收头固定状态，核对结果记录后交接。",
            },
        ],
        checks=["核对预留孔洞位置与附加层范围"],
        records=["接口核对记录"],
        visual_intent="接口关系示意（非施工详图）",
        evidence=[ev1, ev2],
    )


def _protection_card() -> dict:
    ev = _evidence("b04", 2, 1, "检查项目 | 控制要求 | 检查方法")
    return _reusable(
        capability_id="book.finish.protection",
        terms={"canonical": "成品保护层", "aliases": []},
        discipline="建筑工程",
        division="成品保护",
        location="已完成面层",
        process="保护层施工",
        plan_types=["施工组织设计"],
        triggers=["成品保护"],
        requires=["防水层验收合格", "材料体系已确定"],
        excludes=["防水层未验收"],
        missing_questions=["保护层材料是什么？"],
        body_blocks=[
            {
                "id": "b01", "category": "process", "order": 1, "sources": [ev["block_id"]],
                "text": "成品保护：已完成防水面层及时设置保护层，未经检查合格不得踩踏、堆物或交叉作业，发现破损立即记录并修补复查。",
            },
        ],
        checks=["检查保护层完整性"],
        records=["成品保护巡查记录"],
        visual_intent="保护层层次示意（非施工详图）",
        evidence=[ev],
    )


def _alt_roof_card() -> dict:
    ev = _evidence("b03", 3, 1, "节点详图另一来源：附加层宽度不得小于300mm，收头采用另一来源做法。", figure_ref="图 1")
    return _reusable(
        capability_id="book.roof.penetration.alt",
        terms={"canonical": "防水层", "aliases": []},
        discipline="建筑工程",
        division="屋面防水",
        location="屋面穿出构件",
        process="屋面防水细部施工",
        triggers=["屋面穿出构件防水节点"],
        requires=["涉及屋面防水", "材料体系已确定", "节点详图已提供"],
        excludes=["仅地下室外墙"],
        missing_questions=["节点详图编号是什么？"],
        body_blocks=[
            {
                "id": "b01", "category": "process", "order": 1, "sources": [ev["block_id"]],
                "text": "节点详图做法：附加层宽度不得小于300mm，收头按另一来源做法施工，与本项目图纸不一致时两种数值不得拼接。",
            },
        ],
        checks=["核对节点详图数值来源"],
        evidence=[ev],
    )


def _rainy_candidate_card() -> dict:
    ev = _evidence("b03", 1, 1, "雨后应检查基层含水率，合格后方可施工。")
    return make_card(
        "book.seasonal.rainy",
        terms={"canonical": "雨季施工", "aliases": []},
        discipline="建筑工程",
        division="季节性施工",
        location="露天防水作业面",
        process="雨季施工控制",
        triggers=["雨季施工", "雨后复工"],
        requires=["雨季施工条件"],
        excludes=["可正常施工的晴天条件"],
        missing_questions=["天气预报与现场排水条件如何？"],
        body_blocks=[
            {"id": "b01", "category": "process", "order": 1, "sources": [ev["block_id"]],
             "text": "雨后复查：降雨后检查基层含水状态，合格后方可恢复施工。"},
        ],
        evidence=[ev],
        review={"status": "unreviewed", "reviewer": "", "conflicts": []},
    )


def _first_case_cards() -> list[dict]:
    return [_roof_card(), _interface_card(), _protection_card()]


def _first_case_request() -> dict:
    return {
        "tender": {"title": "合成招标屋面防水细部做法", "date": "2026年12月（合成）", "bid_mode": "bright"},
        "mode": "both",
        "synthetic": True,
        "requirements": [
            {
                "req_id": "REQ-ROOF-001",
                "text": "说明屋面防水细部做法及质量控制。",
                "chapter": "屋面防水施工",
                "criterion_id": "SC-ROOF",
                "location": "屋面穿出构件",
                "material": "卷材体系",
                "conditions": ["涉及屋面防水", "节点详图已提供", "存在专业交接", "防水层验收合格"],
                "drawings": [{"drawing_id": "图结-01", "name": "屋面节点详图（合成）"}],
                "topics": ["屋面防水", "质量控制", "成品保护"],
            }
        ],
        "parameters": {
            "material_spec": "卷材体系（合成招标给定）",
            "additional_layer_width": "图纸给定范围（合成，未填数值）",
        },
    }


def _normalized(text: str) -> str:
    import re

    return re.sub(r"\s+", "", text)


def _compile_outside(tmp_path: Path, source: Path, name: str) -> Path:
    dest = tmp_path / name
    shutil.copytree(source, dest)
    exe = shutil.which("typst")
    assert exe is not None
    proc = subprocess.run(
        [exe, "compile", "main.typ"], cwd=dest, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=300,
    )
    assert proc.returncode == 0, f"typst compile 失败（exit {proc.returncode}）:\n{(proc.stderr or '')[:2000]}"
    pdf = dest / "main.pdf"
    assert pdf.is_file()
    return pdf


def _pdf_pages(pdf: Path) -> tuple[int, float, float, list[str]]:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    box = reader.pages[0].mediabox
    return len(reader.pages), float(box.width), float(box.height), [(p.extract_text() or "") for p in reader.pages]


# ---------------------------------------------------------------------------
# 首例：资料齐备，双模式同块同文 + 仓外编译
# ---------------------------------------------------------------------------


def test_first_case_complete_same_blocks_both_modes():
    plan = plan_book_skill(_first_case_request(), _first_case_cards())
    assert plan["summary"]["responded"] == 1 and plan["summary"]["gap"] == 0
    assert plan["conflicts"] == [] and plan["pending"] == []
    cov = plan["requirements"][0]
    assert set(cov["selected_cards"]) == {
        "book.roof.penetration", "book.roof.interface", "book.finish.protection"
    }
    bound = plan["bound_blocks"]
    assert "book.roof.penetration/b01" in bound
    assert "卷材体系（合成招标给定）" in bound["book.roof.penetration/b01"]
    assert "{{" not in "".join(bound.values())
    joined = "\n".join(bound.values())
    for section in ("适用范围", "准备与交接", "工序", "检查", "成品保护"):
        assert section in joined, section
    # 证据映射：req_id / 卡片版本 / 块 ID / 证据页区域 / 项目证据
    mapping = next(m for m in plan["evidence"] if m["qualified_id"] == "book.roof.penetration/b01")
    assert mapping["req_id"] == "REQ-ROOF-001"
    assert mapping["card_version"] == "1.0.0"
    assert mapping["project_evidence"]["drawings"][0]["drawing_id"] == "图结-01"
    assert "material_spec" in mapping["project_evidence"]["facts_used"]
    assert mapping["project_evidence"]["criterion_id"] == "SC-ROOF"
    ev_entry = mapping["evidence"][0]
    assert ev_entry["page_no"] == 1 and ev_entry["region"]
    assert ev_entry["source_id"] == BY_ROOT["b01"]["source_id"]


@NEEDS_TYPST
def test_first_case_typst_compile_both_modes_outside(tmp_path):
    plan = plan_book_skill(_first_case_request(), _first_case_cards())
    out = tmp_path / "proj"
    report = write_book_skill_project(plan, out)
    assert report["ok"] and len(report["visual_pages"]) >= 6

    doc_pdf = _compile_outside(tmp_path, out / "source" / "document", "doc-copy")
    doc_pages, doc_w, doc_h, doc_texts = _pdf_pages(doc_pdf)
    assert doc_pages >= 2
    assert abs(doc_w - 595.28) <= 2.0 and abs(doc_h - 841.89) <= 2.0  # A4 pt
    doc_joined = _normalized("\n".join(doc_texts))

    vis_pdf = _compile_outside(tmp_path, out / "source" / "visual", "vis-copy")
    vis_pages, vis_w, vis_h, vis_texts = _pdf_pages(vis_pdf)
    assert vis_pages == len(report["visual_pages"])
    assert abs(vis_w - 960.0) <= 1.0 and abs(vis_h - 540.0) <= 1.0  # 16:9 pt
    vis_joined = _normalized("\n".join(vis_texts))

    for needle in ("适用范围", "准备与交接", "工序", "检查", "成品保护", "卷材体系（合成招标给定）"):
        assert _normalized(needle) in doc_joined, needle
    for needle in ("非施工详图", "卷材体系（合成招标给定）", "节点示意"):
        assert _normalized(needle) in vis_joined, needle
    # 同块正文两模式一致（关键块全文片段在两份 PDF 中均出现）
    for qualified in ("book.roof.penetration/b01", "book.roof.penetration/b04"):
        snippet = _normalized(plan["bound_blocks"][qualified])[:24]
        assert snippet in doc_joined and snippet in vis_joined, qualified
    print(
        "S31FIRSTCASE "
        f"document_pages={doc_pages} document_pt={doc_w:.1f}x{doc_h:.1f} "
        f"visual_pages={vis_pages} visual_pt={vis_w:.1f}x{vis_h:.1f} "
        f"blocks={sorted(plan['bound_blocks'])[:3]}... gaps={plan['summary']['gaps']}"
    )


# ---------------------------------------------------------------------------
# 反例：去材料停绑 / 改地下室外墙 / 矛盾详图 / 缺卡
# ---------------------------------------------------------------------------


def test_missing_material_stops_binding_and_returns_drawing_questions():
    request = _first_case_request()
    req = request["requirements"][0]
    req["material"] = ""
    request["parameters"] = {"additional_layer_width": "图纸给定范围（合成，未填数值）"}
    plan = plan_book_skill(request, _first_case_cards())
    assert "book.roof.penetration/b03" not in plan["bound_blocks"]
    cov = plan["requirements"][0]
    assert cov["status"] == "gap"
    gap = next(g for g in plan["gaps"] if g["req_id"] == "REQ-ROOF-001")
    assert gap["code"] == "no_matching_card"
    joined_needed = "；".join(gap["needed_materials"])
    assert "图纸核对问题" in joined_needed and "材料体系" in joined_needed
    assert "材料体系是什么" in "；".join(gap.get("missing_questions") or [])
    verdict = next(v for v in cov["verdicts"] if v["capability_id"] == "book.roof.penetration")
    assert "材料体系未定" in verdict["hit_excludes"] or "材料体系已确定" in verdict["missing_requires"]


def test_missing_fact_pending_marker_when_material_present():
    request = _first_case_request()
    request["parameters"] = {"additional_layer_width": "图纸给定范围（合成，未填数值）"}
    plan = plan_book_skill(request, _first_case_cards())
    assert any(p["key"] == "material_spec" for p in plan["pending"])
    assert "【待核：材料体系规格】" in plan["bound_blocks"]["book.roof.penetration/b01"]
    assert plan["requirements"][0]["status"] == "partial"


def test_basement_location_exits_roof_cards_both_modes(tmp_path):
    request = _first_case_request()
    req = request["requirements"][0]
    req.update(
        {
            "text": "说明地下室外墙防水做法及质量控制。",
            "location": "地下室外墙",
            "conditions": ["防水层验收合格"],
            "topics": ["地下室外墙防水"],
        }
    )
    plan = plan_book_skill(request, _first_case_cards())
    cov = plan["requirements"][0]
    assert "book.roof.penetration" not in cov["selected_cards"]
    assert "book.roof.interface" not in cov["selected_cards"]
    assert plan["delivered_by_req"]["REQ-ROOF-001"] == []
    assert plan["bound_blocks"] == {}
    out = tmp_path / "basement"
    write_book_skill_project(plan, out)
    doc_text = "".join(
        p.read_text(encoding="utf-8") for p in (out / "source" / "document" / "chapters").glob("*.typ")
    )
    vis_text = "".join(p.read_text(encoding="utf-8") for p in (out / "source" / "visual" / "pages").glob("*.typ"))
    assert "book.roof.penetration/b03" not in doc_text
    assert "工序拆解" not in vis_text
    assert "REQ-ROOF-001" in doc_text and "REQ-ROOF-001" in vis_text


def test_conflicting_node_detail_both_sources_in_internal_table(tmp_path):
    plan = plan_book_skill(_first_case_request(), [_roof_card(), _alt_roof_card()])
    conflict = next(c for c in plan["conflicts"] if c["code"] == "node_detail_conflict")
    caps = {s["capability_id"] for s in conflict["sources"]}
    assert caps == {"book.roof.penetration", "book.roof.penetration.alt"}
    assert plan["delivered_by_req"]["REQ-ROOF-001"] == []
    assert "book.roof.penetration/b01" not in plan["bound_blocks"]
    out = tmp_path / "conflict"
    write_book_skill_project(plan, out)
    doc = json.loads((out / "internal" / "conflicts.json").read_text(encoding="utf-8"))
    assert doc["count"] == 1
    joined = json.dumps(doc, ensure_ascii=False)
    assert "book.roof.penetration" in joined and "book.roof.penetration.alt" in joined
    assert BY_ROOT["b01"]["source_id"] in joined and BY_ROOT["b03"]["source_id"] in joined


def test_missing_card_gap_and_candidate_card_not_reusable():
    request = {
        "tender": {"title": "合成招标雨季", "bid_mode": "bright"},
        "mode": "both",
        "requirements": [
            {
                "req_id": "REQ-RAIN-001",
                "text": "说明雨季施工安排与雨后复查要求。",
                "mandatory": True,
                "location": "露天防水作业面",
                "conditions": ["雨季施工条件"],
                "topics": ["雨季施工"],
            }
        ],
    }
    plan = plan_book_skill(request, _first_case_cards() + [_rainy_candidate_card()])
    cov = plan["requirements"][0]
    assert cov["status"] == "mandatory_gap"
    assert plan["summary"]["mandatory_gap_req_ids"] == ["REQ-RAIN-001"]
    verdict = next(v for v in cov["verdicts"] if v["capability_id"] == "book.seasonal.rainy")
    assert verdict["selected"] is False
    assert any("非 reusable" in r for r in verdict["reasons"])
    gap = next(g for g in plan["gaps"] if g["req_id"] == "REQ-RAIN-001")
    assert gap["code"] == "no_matching_card"


def test_project_conflict_input_registered(tmp_path):
    request = _first_case_request()
    request["requirements"][0]["project_conflicts"] = [
        {
            "code": "drawing_conflict",
            "detail": "合成图纸节点详图与卡片数值不一致，列澄清项",
            "sources": [{"drawing_id": "图结-01"}, {"capability_id": "book.roof.penetration"}],
        }
    ]
    plan = plan_book_skill(request, _first_case_cards())
    assert any(c["code"] == "drawing_conflict" for c in plan["conflicts"])
    assert plan["requirements"][0]["status"] == "partial"
    assert plan["complete"] is False
    remaining = {"book.roof.interface", "book.finish.protection"}
    assert set(plan["requirements"][0]["selected_cards"]) == remaining
    assert {b["capability_id"] for b in plan["evidence"]} == remaining
    assert not any(key.startswith("book.roof.penetration/") for key in plan["bound_blocks"])
    out = tmp_path / "conflicted"
    write_book_skill_project(plan, out)
    for mode in ("document", "visual"):
        files = list((out / "source" / mode).rglob("*.typ"))
        assert files
        assert "固定牢固" not in "".join(f.read_text(encoding="utf-8") for f in files)


def test_conflict_without_affected_card_blocks_whole_requirement():
    request = _first_case_request()
    request["requirements"][0]["project_conflicts"] = ["节点图纸互相矛盾"]
    plan = plan_book_skill(request, _first_case_cards())
    assert plan["gaps"][0]["code"] == "conflict_blocked"
    assert not plan["bound_blocks"] and not plan["evidence"]


def test_package_preserves_node_conflicts(tmp_path):
    cards = [_roof_card(), _alt_roof_card()]
    before = plan_book_skill(_first_case_request(), cards)
    build_book_package(cards, tmp_path, "1.0.0")
    after = plan_book_skill(_first_case_request(), tmp_path)
    assert after["conflicts"] == before["conflicts"] != []
    assert after["bound_blocks"] == before["bound_blocks"] == {}
    assert not after["complete"]


def test_supplemental_figure_and_same_page_sources_survive_release(tmp_path):
    roof = _roof_card()
    extra = _evidence("b01", 1, 2, "同页另一块")
    roof["evidence"].append(extra)
    refs = [roof["evidence"][0]["block_id"], extra["block_id"]]
    for block in roof["body_blocks"]:
        block["sources"] = refs
    cards = [_alt_roof_card(), roof]
    before = plan_book_skill(_first_case_request(), cards)
    build_book_package(cards, tmp_path, "1.0.0")
    loaded = load_cards_from_source(tmp_path)["cards"]
    restored = next(c for c in loaded if c["capability_id"] == roof["capability_id"])
    assert restored["body_blocks"][0]["sources"] == refs
    assert len(restored["evidence"]) == 4
    after = plan_book_skill(_first_case_request(), loaded)
    assert after["conflicts"] == before["conflicts"] != []
    assert after["bound_blocks"] == {}


@pytest.mark.parametrize("sources", [[], ["dst-eeeeeeeeeeee#p999#b01"]])
def test_body_requires_reviewed_evidence_even_for_known_blocks(tmp_path, sources):
    card = _roof_card()
    card["body_blocks"][0]["sources"] = sources
    known = {ev["block_id"]: {} for ev in card["evidence"]}
    known.update({sid: {} for sid in sources})
    assert reusable_blockers(card, known_blocks=known)
    assert not plan_book_skill(_first_case_request(), [card])["bound_blocks"]
    with pytest.raises(BookSkillError, match="复核失败"):
        build_book_package([card], tmp_path, "1.0.0")
    if sources:
        with pytest.raises(BookCardError):
            card_to_module(card)
        sid = "dst-eeeeeeeeeeee"
        assert find_cards_by_source([card], sid) == [card["capability_id"]]
        assert revoke_source([card], sid)["cards"][0]["status"] == "retired"


@pytest.mark.parametrize("reverse", [True, False])
def test_duplicate_capability_cannot_override_reviewed_card(tmp_path, reverse):
    live = _roof_card()
    retired = transition_card(live, "retired")
    retired["body_blocks"][0]["text"] = "撤销文字"
    cards = [retired, live] if reverse else [live, retired]
    with pytest.raises(BookSkillError) as exc:
        plan_book_skill(_first_case_request(), cards)
    assert exc.value.code == "duplicate_card"
    with pytest.raises(BookSkillError) as exc:
        build_book_package(cards, tmp_path, "1.0.0")
    assert exc.value.code == "duplicate_card"


def test_missing_evidence_or_changed_projection_not_reusable(tmp_path):
    card = _roof_card()
    build_book_package([card], tmp_path, "1.0.0")
    projection = load_cards_from_source(tmp_path)["cards"][0]
    assert plan_book_skill(_first_case_request(), [projection])["complete"]
    projection["body_blocks"][0]["text"] = "复核后篡改"
    card["evidence"] = []
    card["package_verified"] = True
    for invalid in (projection, card, dict(projection)):
        plan = plan_book_skill(_first_case_request(), [invalid])
        assert not plan["complete"] and not plan["evidence"]
        assert not plan["bound_blocks"]
    with pytest.raises(BookSkillError, match="复核失败"):
        build_book_package([card], tmp_path, "2.0.0")


# ---------------------------------------------------------------------------
# 证据离线 / 来源撤销 / 包缺失
# ---------------------------------------------------------------------------


def test_evidence_offline_not_forged():
    plan = plan_book_skill(_first_case_request(), _first_case_cards(), evidence_online=False)
    assert plan["evidence"]
    for mapping in plan["evidence"]:
        for ev in mapping["evidence"]:
            assert ev["availability"] == "offline"
            assert "未回看原页" in ev["lookup_note"]
    assert plan["bound_blocks"], "离线时包内登记仍可套用正文"
    assert plan["summary"]["responded"] == 1


def test_revoked_source_excludes_card():
    plan = plan_book_skill(
        _first_case_request(), _first_case_cards(), revoked_sources={BY_ROOT["b01"]["source_id"]}
    )
    assert "book.roof.penetration/b01" not in plan["bound_blocks"]
    verdict = next(
        v for v in plan["requirements"][0]["verdicts"] if v["capability_id"] == "book.roof.penetration"
    )
    assert any("已撤销" in r for r in verdict["reasons"])


def test_package_missing_gap_not_filled():
    loaded = load_cards_from_source("C:/nonexistent-book-library-for-test", expected_kind="private")
    assert loaded["cards"] == []
    assert loaded["gaps"][0]["code"] == "package_missing"
    assert "离线" in loaded["gaps"][0]["detail"]


# ---------------------------------------------------------------------------
# 私有包：构建/加载/资产/泄漏/回退/公开拒绝
# ---------------------------------------------------------------------------


def test_private_request_requires_verified_release_path(tmp_path):
    cards = [_roof_card()]
    request = _first_case_request()
    assert plan_book_skill(request, cards)["complete"]
    request["expected_kind"] = "private"
    for source in (
        cards,
        {"cards": cards, "package_kind": "public_synthetic"},
        {"cards": cards, "package_kind": "private", "assets_report": {"ok": True}},
        {"package": {"cards": cards, "expected_kind": "public_synthetic"}},
    ):
        result = plan_book_skill(request, source)
        assert not result["complete"] and not result["bound_blocks"]
        assert result["gaps"][0]["code"] == "package_kind_mismatch"
        assert result["source_info"]["package_kind"] != "private"
    assert not plan_book_skill(_first_case_request(), cards, expected_kind="private")["complete"]
    build_book_package(cards, tmp_path, "1.0.0")
    plan = plan_book_skill(request, tmp_path)
    assert plan["complete"] and plan["source_info"]["package_kind"] == "private"
    assert not plan_book_skill(request, plan["_cards"])["complete"]


def test_book_package_build_load_asset_and_rollback(tmp_path):
    library = tmp_path / "book-library"
    asset_bytes = b"<svg><text>synthetic</text></svg>"
    built = build_book_package(
        _first_case_cards(), library, "1.0.0", package_kind="private",
        assets={"node-schematic.svg": asset_bytes},
    )
    assert built["ok"] and built["asset_count"] == 1
    release = Path(built["release_dir"])
    manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["assets"]["assets/node-schematic.svg"]["sha256"] == sha256_hex(asset_bytes)
    assert manifest["assets"]["assets/node-schematic.svg"]["sha256"] == hashlib.sha256(asset_bytes).hexdigest()

    loaded = load_cards_from_source(library, expected_kind="private")
    assert loaded["gaps"] == []
    caps = {c["capability_id"]: c for c in loaded["cards"]}
    assert set(caps) == {"book.roof.penetration", "book.roof.interface", "book.finish.protection"}
    assert all(c["status"] == "reusable" for c in caps.values())
    roof_b01 = next(b for b in caps["book.roof.penetration"]["body_blocks"] if b["id"] == "b01")
    assert "{{material_spec}}" in roof_b01["text"]
    assert caps["book.roof.penetration"]["evidence"], "包后证据页/区域可重构"

    # 断源：建库工作区已由构建函数清理，包自足加载不依赖原卡来源（仅包目录）。
    plan = plan_book_skill(_first_case_request(), loaded["cards"])
    assert plan["summary"]["responded"] == 1

    # v2 改文后回退到 v1，加载内容恢复 v1。
    v2_cards = _first_case_cards()
    v2_cards[0]["body_blocks"][0]["text"] = (
        "适用范围（第二版合成）：本卡适用于屋面防水细部做法，材料体系为{{material_spec}}，构造层次以图纸为准。"
    )
    build_book_package(v2_cards, library, "2.0.0", package_kind="private")
    loaded_v2 = load_cards_from_source(library, expected_kind="private")
    v2_text = next(
        b["text"] for c in loaded_v2["cards"] if c["capability_id"] == "book.roof.penetration"
        for b in c["body_blocks"] if b["id"] == "b01"
    )
    assert "第二版合成" in v2_text
    rollback_book_package(library, "1.0.0")
    loaded_back = load_cards_from_source(library, expected_kind="private")
    back_text = next(
        b["text"] for c in loaded_back["cards"] if c["capability_id"] == "book.roof.penetration"
        for b in c["body_blocks"] if b["id"] == "b01"
    )
    assert "第二版合成" not in back_text and "{{material_spec}}" in back_text


def test_private_asset_leak_detected(tmp_path):
    library = tmp_path / "lib"
    built = build_book_package(
        _first_case_cards(), library, "1.0.0", package_kind="private",
        assets={"node-schematic.svg": b"<svg>synthetic</svg>"},
    )
    release = Path(built["release_dir"])
    # 未登记可执行资产泄漏 + 篡改已登记资产，均须检出。
    (release / "assets" / "secret.exe").write_bytes(b"leak")
    report = validate_book_assets(release, "private")
    assert report["ok"] is False
    codes = {e["code"] for e in report["errors"]}
    assert codes & {"asset_unlisted", "asset_not_whitelisted", "asset_forbidden"} or any(
        "secret" in e.get("path", "") for e in report["errors"]
    )
    (release / "assets" / "secret.exe").unlink()
    (release / "assets" / "node-schematic.svg").write_bytes(b"tampered")
    tampered = validate_book_assets(release, "private")
    assert tampered["ok"] is False
    assert any(e["code"] == "asset_hash_mismatch" for e in tampered["errors"])


def test_public_synthetic_rejects_assets_and_private_mismatch(tmp_path):
    with pytest.raises(BookSkillError) as excinfo:
        build_book_package(
            _first_case_cards(), tmp_path / "pub", "1.0.0", package_kind="public_synthetic",
            assets={"node.svg": b"<svg/>"},
        )
    assert excinfo.value.code == "public_asset_forbidden"

    built = build_book_package(
        _first_case_cards(), tmp_path / "pub2", "1.0.0", package_kind="public_synthetic"
    )
    assert built["ok"]
    loaded = load_cards_from_source(tmp_path / "pub2", expected_kind="private")
    assert loaded["cards"] == []
    assert loaded["gaps"][0]["code"] == "package_kind_mismatch"


def test_non_reusable_card_skipped_in_package(tmp_path):
    built = build_book_package(
        _first_case_cards() + [_rainy_candidate_card()], tmp_path / "lib3", "1.0.0", package_kind="private"
    )
    assert "book.seasonal.rainy" in {s["capability_id"] for s in built["skipped"]}
    assert "book.seasonal.rainy" not in built["module_ids"]
