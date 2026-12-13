"""S46 四样板结构验收（全合成内容）。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from tenderblueprint.distill.plan_quality import (
    SECTION_DEFS,
    build_index_report,
    check_plan,
    find_numeric_claims,
    load_plan,
    load_plans_index,
)
from tenderblueprint.standards.seed import SAMPLE_VERSIONS

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "examples" / "method-plans"
INDEX = BASE / "index.json"
PILOT_DIRS = {
    "s46-js-roof-waterproof": BASE / "js-roof-waterproof",
    "s46-sh-renovation": BASE / "sh-renovation",
    "s46-zj-steel-residential": BASE / "zj-steel-residential",
    "s46-mep-duct-insulation": BASE / "mep-duct-insulation",
}
SEED_CODES = {v["code"] for v in SAMPLE_VERSIONS}
SEED_IDS = {v["standard_id"] for v in SAMPLE_VERSIONS}


def _all_text(pilot_dir: Path) -> str:
    parts = []
    for name in ("plan.json", "body.md", "figures.json", "variants.json", "forbidden-case.json"):
        parts.append((pilot_dir / name).read_text(encoding="utf-8"))
    return "\n".join(parts)


def test_four_pilots_complete_structure():
    plans, _registry = load_plans_index(INDEX)
    assert {p["pilot_id"] for p in plans} == set(PILOT_DIRS)
    for plan in plans:
        assert plan["synthetic"] is True
        assert plan["release_ready"] if "release_ready" in plan else True
        report = check_plan(plan)
        assert report["complete_draft"] is True, (plan["pilot_id"], report["blockers"])
        assert report["summary"]["complete"] == 13
        assert report["release_ready"] is False


def test_each_pilot_has_body_figures_variants_forbidden_sources():
    plans, _ = load_plans_index(INDEX)
    for plan in plans:
        pdir = PILOT_DIRS[plan["pilot_id"]]
        body = (pdir / "body.md").read_text(encoding="utf-8")
        for _key, label in SECTION_DEFS:
            assert f"## {label}" in body, (plan["pilot_id"], label)
        figs = load_plan(pdir / "figures.json")
        assert [f["figure_id"] for f in figs["figures"]] == [f["figure_id"] for f in plan["figures"]]
        variants = load_plan(pdir / "variants.json")
        assert len(variants["variants"]) == 2
        case = load_plan(pdir / "forbidden-case.json")["forbidden_case"]
        assert case["description"] and case["why_forbidden"]
        # 逐段来源：每个栏目均有非空来源
        for sec in plan["sections"]:
            assert sec["sources"], (plan["pilot_id"], sec["section_key"])
        assert plan["category_units"]


def test_standard_refs_use_s44_records_with_pending():
    plans, _ = load_plans_index(INDEX)
    seen = 0
    for plan in plans:
        for sec in plan["sections"]:
            for src in sec["sources"]:
                if src.get("kind") == "standard":
                    seen += 1
                    assert src["standard_code"] in SEED_CODES, src
                    assert src["review_status"] == "pending_review", src  # 待核标记保留
                    if src.get("source_id", "").startswith("STD-"):
                        assert src["source_id"] in SEED_IDS, src
    assert seen >= 4


def test_js_roof_roll_and_coating_candidates():
    text = _all_text(PILOT_DIRS["s46-js-roof-waterproof"])
    assert "卷材" in text and "涂膜" in text
    assert "层间检查" in text
    assert "不填层厚" in text
    variants = load_plan(PILOT_DIRS["s46-js-roof-waterproof"] / "variants.json")["variants"]
    assert {v["variant_id"] for v in variants} == {"JS-V-COIL", "JS-V-COAT"}
    case = load_plan(PILOT_DIRS["s46-js-roof-waterproof"] / "forbidden-case.json")["forbidden_case"]
    assert "节点图" in case["description"] and "退出" in case["why_forbidden"]


def test_sh_renovation_separation_and_old_basis():
    text = _all_text(PILOT_DIRS["s46-sh-renovation"])
    for kw in ("既有条件", "拆改边界", "样板确认", "工种移交", "地坪", "成品保护"):
        assert kw in text, kw
    assert "不得混用" in text
    case = load_plan(PILOT_DIRS["s46-sh-renovation"] / "forbidden-case.json")["forbidden_case"]
    assert "旧版" in case["description"]
    variants = load_plan(PILOT_DIRS["s46-sh-renovation"] / "variants.json")["variants"]
    names = " ".join(v["name"] for v in variants)
    assert "住宅" in names and "公共建筑" in names


def test_zj_steel_factory_revocation_and_gaps():
    plan_path = PILOT_DIRS["s46-zj-steel-residential"] / "plan.json"
    plan = load_plan(plan_path)
    assert plan["special_design"]["required"] is True
    assert plan["special_design"]["gaps"]
    text = _all_text(PILOT_DIRS["s46-zj-steel-residential"])
    for kw in ("构件验收", "工序接口", "专业检验", "质量记录"):
        assert kw in text, kw
    variants = load_plan(PILOT_DIRS["s46-zj-steel-residential"] / "variants.json")["variants"]
    assert any("厂房" in v["effect"] and "撤销" in v["effect"] for v in variants)
    case = load_plan(PILOT_DIRS["s46-zj-steel-residential"] / "forbidden-case.json")["forbidden_case"]
    assert "桥梁" in case["description"]


def test_mep_system_registration_and_rejudge():
    text = _all_text(PILOT_DIRS["s46-mep-duct-insulation"])
    for kw in ("系统号", "区段", "保温", "移交", "仪器记录"):
        assert kw in text, kw
    variants = load_plan(PILOT_DIRS["s46-mep-duct-insulation"] / "variants.json")["variants"]
    assert any("重新判定" in v["effect"] for v in variants)
    assert "保留待核" in text or "待核项" in text


def test_no_real_bid_markers_or_absolute_paths():
    for pid, pdir in PILOT_DIRS.items():
        text = _all_text(pdir)
        assert "有限公司" not in text, pid
        assert not re.search(r"[A-Za-z]:[\\/]", text), pid
        assert not re.search(r"\d{11,}", text), pid
        # 样板正文不得含无依据数值主张（图号/编号中的纯数字不带单位不命中）
        body = (pdir / "body.md").read_text(encoding="utf-8")
        assert find_numeric_claims(body) == [], (pid, find_numeric_claims(body))


def test_committed_report_matches_recomputed():
    committed = load_plan(BASE / "report.json")
    recomputed = build_index_report(INDEX)
    assert committed["format"] == recomputed["format"]
    assert committed["category_stats"]["summary"] == recomputed["category_stats"]["summary"]
    assert [p["pilot_id"] for p in committed["pilots"]] == [p["pilot_id"] for p in recomputed["pilots"]]
    for a, b in zip(committed["pilots"], recomputed["pilots"], strict=True):
        assert a["summary"] == b["summary"], a["pilot_id"]


def test_index_denominator_and_gaps_honest():
    idx = load_plan(INDEX)
    assert idx["synthetic"] is True
    report = json.loads((BASE / "report.json").read_text(encoding="utf-8"))
    units = report["category_stats"]["units"]
    assert len(units) == 42
    gaps = [u for u in units if not u["complete_draft"]]
    assert len(gaps) == 38
    assert all(u["gap"] for u in gaps)
