"""S06 数据驱动双模式正文切片：真实构建、变参一致性与合成边界。"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "e2e" / "run_content_slice.py"
HVAC = ROOT / "examples" / "flow-hvac"


def _load_script():
    spec = importlib.util.spec_from_file_location("run_content_slice", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _typst_has_font(family: str) -> bool:
    exe = shutil.which("typst")
    if exe is None:
        return False
    import subprocess

    proc = subprocess.run(
        [exe, "fonts"], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    return proc.returncode == 0 and family in (proc.stdout or "")


NEEDS_BUILD = pytest.mark.skipif(
    shutil.which("typst") is None
    or (shutil.which("pdftotext") is None and importlib.util.find_spec("pdfplumber") is None)
    or not (_typst_has_font("SimSun") and _typst_has_font("SimHei")),
    reason="需要 typst、pdftotext -bbox 或 pdfplumber 兜底(S60.1)与 SimSun/SimHei 做真实双模式构建",
)


def test_briefs_are_synthetic_and_complete() -> None:
    for case in ("flow-hvac", "flow-building-renovation", "flow-building-general"):
        brief = json.loads(
            (ROOT / "examples" / case / "content-brief.json").read_text(encoding="utf-8")
        )
        assert brief["synthetic"] is True and brief["draft"] is True
        assert brief["formal_delivery"] is False
        assert brief["bid_mode"] in ("bright", "anonymous"), case
        assert brief["chapters"] and brief["pages"]
        assert brief["scoring_items"], case
        total = sum(item["weight"] for item in brief["scoring_items"])
        assert total == 100, (case, total)
        for item in brief["scoring_items"]:
            assert item["responds_in"] and item["evidence"], item


def test_generated_sources_have_no_fabricated_standard_numbers() -> None:
    script = SCRIPT.read_text(encoding="utf-8")
    # 生成器本身不写标准号；如需规范引用，只能来自已核实来源。
    assert not re.search(r"\b(GB|JGJ|CJJ)\s?\d", script)


def test_materialize_refuses_unowned_existing_and_user_dir(tmp_path) -> None:
    # R01 入口级：无归属标记的既有目录、宿主用户目录都不得被物化清理删除。
    module = _load_script()
    allowed_base = tmp_path / "cache"
    allowed_base.mkdir()
    existing = allowed_base / "proj"
    existing.mkdir()
    sentinel = existing / "sentinel.txt"
    sentinel.write_text("keep-me\n", encoding="utf-8")
    try:
        module.materialize("flow-hvac", existing)
    except Exception as exc:
        assert "unsafe_cleanup" in str(exc) or "拒绝" in str(exc) or "归属" in str(exc), exc
    else:
        raise AssertionError("无归属标记的既有目录被物化清理，哨兵应保持不变")
    assert sentinel.read_text(encoding="utf-8") == "keep-me\n"

    home_like = tmp_path / "home"
    home_like.mkdir()
    home_sentinel = home_like / "sentinel.txt"
    home_sentinel.write_text("keep-home\n", encoding="utf-8")
    try:
        module.materialize("flow-hvac", home_like)
    except Exception as exc:
        assert "unsafe_cleanup" in str(exc) or "拒绝" in str(exc) or "归属" in str(exc), exc
    else:
        raise AssertionError("用户目录被物化清理，哨兵应保持不变")
    assert home_sentinel.read_text(encoding="utf-8") == "keep-home\n"


@NEEDS_BUILD
def test_hvac_dual_mode_build_and_consistency(tmp_path) -> None:
    module = _load_script()
    summary = module.run_slice("flow-hvac", "a", tmp_path / "a", build=True)
    doc = summary["document"]
    vis = summary["visual"]
    assert 12 <= doc["pages"] <= 20, doc
    assert 10 <= vis["pages"] <= 14, vis
    assert summary["synthetic"] is True and summary["draft"] is True
    assert summary["formal_export"].startswith("not_run")
    keys = summary["key_numbers"]
    assert keys["finish_date"] == "2026-12-31"
    assert keys["labor_peak"] == 13.0
    project = Path(summary["project"])
    for rel in (
        "analysis/work-packages.json",
        "plans/flow.json",
        "plans/handover.json",
        "plans/labor.json",
    ):
        assert (project / rel).is_file(), rel
    chapters = sorted((project / "chapters").glob("*.typ"))
    assert len(chapters) == len(json.loads((project / "data" / "document_config.json").read_text(encoding="utf-8"))["chapters"])
    chapter = "\n".join(p.read_text(encoding="utf-8") for p in chapters)
    assert "table.header" in chapter and "repeat: true" in chapter
    assert "图" in chapter or "表" in chapter
    pages = sorted((project / "pages").glob("*.typ"))
    assert 10 <= len(pages) <= 14


@NEEDS_BUILD
def test_variant_changes_numbers_and_pages(tmp_path) -> None:
    module = _load_script()
    base = module.run_slice("flow-hvac", "a", tmp_path / "a", build=True)
    variant = module.run_slice("flow-hvac", "b", tmp_path / "b", build=True)
    assert variant["key_numbers"]["finish_date"] != base["key_numbers"]["finish_date"]
    assert variant["key_numbers"]["labor_peak"] != base["key_numbers"]["labor_peak"]
    assert variant["document"]["pages"] >= base["document"]["pages"]
    var_text = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((Path(variant["project"]) / "chapters").glob("*.typ"))
    )
    assert "2027-01-05" in var_text
    # 基础完成日仍可作为个别活动/历史日期出现，不能据此判旧值残留；以 finish_date 与
    # 摘要页的完成日字段为准。


@NEEDS_BUILD
def test_building_renovation_dual_mode_and_variant(tmp_path) -> None:
    module = _load_script()
    base = module.run_slice("flow-building-renovation", "a", tmp_path / "a", build=True)
    assert 12 <= base["document"]["pages"] <= 20, base["document"]
    assert 10 <= base["visual"]["pages"] <= 14, base["visual"]
    assert base["key_numbers"]["finish_date"] == "2026-12-30"
    assert base["key_numbers"]["labor_peak"] == 7.0
    variant = module.run_slice("flow-building-renovation", "b", tmp_path / "b", build=True)
    assert variant["key_numbers"]["finish_date"] == "2026-12-31"
    assert variant["key_numbers"]["labor_peak"] == 8.0
    assert variant["key_numbers"]["finish_date"] != base["key_numbers"]["finish_date"]
    var_text = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted((Path(variant["project"]) / "chapters").glob("*.typ"))
    )
    assert "2026-12-31" in var_text


@NEEDS_BUILD
def test_full_draft_pipeline(tmp_path) -> None:
    module = _load_script()
    summary = module.run_slice(
        "flow-building-renovation", "a", tmp_path / "p", build=True, pipeline=True
    )
    pipeline = summary["pipeline"]
    assert [s["exit"] for s in pipeline["steps"]] == [0, 0, 0, 0]
    assert pipeline["draft"] is True
    files = pipeline["files"]
    assert {f["kind"] for f in files} == {"document", "visual"}
    assert next(f for f in files if f["kind"] == "document")["pages"] == 14
    assert next(f for f in files if f["kind"] == "visual")["pages"] == 12
    scoring = pipeline["scoring"]
    assert scoring["criteria_count"] == 4 and scoring["total_max"] == 100.0
    assert scoring["certain_score"] == 0.0
    assert scoring["conservative_low"] == 0.0
    assert scoring["optimistic_high"] == 100.0
    assert pipeline["review"]["blockers"] is True
    assert pipeline["machine_prescreen"]["scope"] == "machine_prescreen_only"
    assert pipeline["machine_prescreen"]["status"] == "ok"
    assert Path(pipeline["draft_manifest"]).is_file()
    project = Path(summary["project"])
    blocks = json.loads((project / "data" / "content_blocks.json").read_text(encoding="utf-8"))
    assert len(blocks) == 8
    assert all(b["criterion_ids"] for b in blocks)
    block_pages = json.loads(
        (project / "build" / "document" / "block-page-index.json").read_text(encoding="utf-8")
    )
    assert {b["block_id"] for b in blocks} == {b["block_id"] for b in block_pages}
    assert all(isinstance(b["page"], int) and b["page"] >= 1 for b in block_pages)
    # R06：每块同时保留全部页码列表（pages/pdf_pages）且 page 为最小页。
    assert all(
        b.get("pages") == b.get("pdf_pages")
        and b["pages"]
        and b["page"] == min(b["pages"])
        and b["pages"] == sorted(set(b["pages"]))
        for b in block_pages
    )
    matrix = json.loads((project / "analysis" / "response-matrix.json").read_text(encoding="utf-8"))
    for row in matrix["rows"]:
        if row["kind"] != "criterion":
            continue
        linked = [b["block_id"] for b in blocks if row["id"] in (b.get("criterion_ids") or [])]
        page_by_block = {b["block_id"]: b.get("pages") or [b["page"]] for b in block_pages}
        expected_pages = sorted({p for bid in linked for p in page_by_block.get(bid, [])})
        assert row["pdf_pages"] == expected_pages, row
        assert row["pdf_page"] == (expected_pages[0] if expected_pages else None), row
        assert row["page_source"] == ("blocks" if expected_pages else "unavailable"), row
    # 合成草稿没有真实证据/评分：矩阵必须显式报告 4 项无证据，不得假装已覆盖。
    assert matrix["summary"]["criteria_without_evidence"] == 4
    assert matrix["summary"]["criteria_covered"] == 0


def _synthetic_disordered_brief() -> dict:
    return {
        "chapters": [
            {"id": "ch1", "title": "一", "scoring_ids": []},
            {"id": "ch2", "title": "二", "scoring_ids": []},
            {"id": "ch3", "title": "三", "scoring_ids": []},
            {"id": "ch4", "title": "四", "scoring_ids": []},
            {"id": "ch5", "title": "五", "scoring_ids": []},
        ],
        "scoring_items": [
            # 乱序：第一项不应得到 ch1（旧按枚举序号猜章节）。
            {"id": "SC-02", "name": "进度", "weight": 40, "responds_in": "文字型第5章", "evidence": "x"},
            {"id": "SC-01", "name": "组织", "weight": 40, "responds_in": "文字型第2章、第3章", "evidence": "y"},
            {"id": "SC-99", "name": "无映射", "weight": 20, "responds_in": "", "evidence": "z"},
        ],
    }


def test_scoring_inputs_chapter_from_mapping_not_enumeration(tmp_path) -> None:
    module = _load_script()
    from tenderblueprint.workflow.state import init_project

    project = tmp_path / "proj"
    init_project(project, name="评分映射测试")
    (project / "data" / "content_blocks.json").write_text(
        json.dumps(
            [
                {"block_id": "blk-sched", "chapter": "ch5", "criterion_ids": ["SC-02"], "status": "draft"},
                {"block_id": "blk-org-1", "chapter": "ch2", "criterion_ids": ["SC-01"], "status": "draft"},
                {"block_id": "blk-org-2", "chapter": "ch3", "criterion_ids": ["SC-01"], "status": "draft"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    module.write_scoring_inputs(project, _synthetic_disordered_brief())
    criteria = json.loads((project / "data" / "criteria.json").read_text(encoding="utf-8"))
    by_id = {c["criterion_id"]: c for c in criteria}
    assert [c["criterion_id"] for c in criteria] == ["SC-02", "SC-01", "SC-99"]
    assert by_id["SC-02"]["chapter_id"] == "ch5"
    assert by_id["SC-02"]["chapter_ids"] == ["ch5"]
    assert by_id["SC-02"]["location_status"] == "located"
    assert by_id["SC-01"]["chapter_id"] == "ch2"
    assert by_id["SC-01"]["chapter_ids"] == ["ch2", "ch3"]
    assert by_id["SC-99"]["chapter_id"] == ""
    assert by_id["SC-99"]["chapter_ids"] == []
    assert by_id["SC-99"]["location_status"] == "unlocated"


def test_scoring_inputs_matrix_multi_page_complete(tmp_path) -> None:
    module = _load_script()
    from tenderblueprint.requirements.matrix import build_response_matrix
    from tenderblueprint.workflow.state import init_project

    project = tmp_path / "proj2"
    init_project(project, name="矩阵多页测试")
    (project / "data" / "content_blocks.json").write_text(
        json.dumps(
            [
                {"block_id": "blk-sched", "chapter": "ch5", "criterion_ids": ["SC-02"], "status": "draft"},
                {"block_id": "blk-org-1", "chapter": "ch2", "criterion_ids": ["SC-01"], "status": "draft"},
                {"block_id": "blk-org-2", "chapter": "ch3", "criterion_ids": ["SC-01"], "status": "draft"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    module.write_scoring_inputs(project, _synthetic_disordered_brief())
    (project / "build" / "document").mkdir(parents=True, exist_ok=True)
    (project / "build" / "document" / "block-page-index.json").write_text(
        json.dumps(
            [
                {"block_id": "blk-org-2", "page": 9, "pages": [9]},
                {"block_id": "blk-org-1", "page": 3, "pages": [3]},
                {"block_id": "blk-sched", "page": 12, "pages": [12]},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    report = build_response_matrix(project)
    rows = {r["id"]: r for r in report["rows"] if r["kind"] == "criterion"}
    assert rows["SC-01"]["pdf_pages"] == [3, 9]
    assert rows["SC-01"]["pdf_page"] == 3
    assert rows["SC-01"]["page_source"] == "blocks"
    assert rows["SC-02"]["pdf_pages"] == [12]
    assert rows["SC-99"]["pdf_pages"] == []
    assert rows["SC-99"]["pdf_page"] is None
    assert rows["SC-99"]["page_source"] == "unavailable"


@pytest.mark.parametrize(
    ("case", "variant"),
    [
        (case, variant)
        for case in ("flow-hvac", "flow-building-renovation")
        for variant in ("a", "b")
    ],
)
@NEEDS_BUILD
def test_verify_pipeline_itemwise_all_cases(tmp_path, case, variant) -> None:
    module = _load_script()
    summary = module.run_slice(case, variant, tmp_path / "p", build=True, pipeline=True)
    project = Path(summary["project"])
    brief = json.loads((project / "data" / "content-brief.json").read_text(encoding="utf-8"))
    scoring = module.effective_scoring(brief, variant)
    kn = summary["key_numbers"]

    # 正文与图册分别包含关键数值（不得合并后抽查）。
    doc_text = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((project / "chapters").glob("*.typ"))
    )
    vis_text = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((project / "pages").glob("*.typ"))
    )
    for needle in (
        str(kn["finish_date"]),
        str(kn["deadline_date"]),
        module.fmt_num(kn["labor_peak"]),
        module.fmt_num(kn["scheduled_person_days"]),
        module.fmt_num(kn["man_days_nominal"]),
        module.fmt_num(kn["duration_workdays"]),
    ):
        assert needle in doc_text, f"正文缺 {needle}"
        assert needle in vis_text, f"图册缺 {needle}"

    # 评分输入逐项等于变参后的有效权重。
    criteria = json.loads((project / "data" / "criteria.json").read_text(encoding="utf-8"))
    assert [c["criterion_id"] for c in criteria] == [s["id"] for s in scoring]
    for crit, item in zip(criteria, scoring, strict=True):
        assert float(crit["max_score"]) == float(item["weight"]), crit
        assert float(crit["score_low"]) == 0.0, crit
        assert float(crit["score_high"]) == float(item["weight"]), crit
        assert crit["status"] == "unknown", crit
    rules = json.loads((project / "data" / "scoring_rules.json").read_text(encoding="utf-8"))
    assert float(rules["declared_total"]) == sum(float(s["weight"]) for s in scoring) == 100.0

    # 响应矩阵行页码与 block-page-index 逐项一致，多页保留全部。
    blocks = json.loads((project / "data" / "content_blocks.json").read_text(encoding="utf-8"))
    block_index = json.loads(
        (project / "build" / "document" / "block-page-index.json").read_text(encoding="utf-8")
    )
    page_by_block = {
        e["block_id"]: sorted(set(e.get("pages") or e.get("pdf_pages") or [e["page"]]))
        for e in block_index
    }
    matrix = json.loads((project / "analysis" / "response-matrix.json").read_text(encoding="utf-8"))
    weight_by_id = {s["id"]: s["weight"] for s in scoring}
    for row in matrix["rows"]:
        if row["kind"] != "criterion":
            continue
        linked = [
            b["block_id"] for b in blocks if row["id"] in (b.get("criterion_ids") or [])
        ]
        expected_pages = sorted({p for bid in linked for p in page_by_block.get(bid, [])})
        assert row["pdf_pages"] == expected_pages, row
        assert row["pdf_page"] == (expected_pages[0] if expected_pages else None), row
        assert row["page_source"] == ("blocks" if expected_pages else "unavailable"), row
        assert float(row["max_score"]) == float(weight_by_id[row["id"]]), row

    # 评分报告与 criteria.json / scoring_rules.json 一致；复核与矩阵 blockers 一致。
    scoring_report = json.loads(
        (project / "review" / "scoring-report.json").read_text(encoding="utf-8")
    )
    assert float(scoring_report["total_max"]) == 100.0
    assert float(scoring_report["declared_total"]) == float(rules["declared_total"])
    assert float(scoring_report["certain_score"]) == 0.0
    assert float(scoring_report["conservative_low"]) == 0.0
    assert float(scoring_report["optimistic_high"]) == 100.0
    assert scoring_report["coverage"] == 0
    assert sorted(scoring_report["unknown_ids"]) == sorted(item["id"] for item in scoring)
    for item in scoring:
        assert scoring_report["criteria"][item["id"]]["status"] == "needs_review"
        detail = scoring_report["criteria"][item["id"]]
        assert float(detail["max_score"]) == float(item["weight"]), detail
        assert float(detail["score_low"]) == 0.0, detail
        assert float(detail["score_high"]) == float(item["weight"]), detail
    review = json.loads((project / "review" / "review-plan.json").read_text(encoding="utf-8"))
    assert review["blockers"] == matrix["summary"]["blockers"]
    assert [s["exit"] for s in summary["pipeline"]["steps"]] == [0, 0, 0, 0]
    assert summary["pipeline_artifacts"]["required"] is True
    assert all(summary["pipeline_artifacts"]["present"].values())


@pytest.mark.parametrize(
    "case", ("flow-hvac", "flow-building-renovation", "flow-building-general")
)
def test_variant_ab_differences_only_in_specified_fields(tmp_path, case) -> None:
    module = _load_script()
    base = module.run_slice(case, "a", tmp_path / "a", build=False)
    variant = module.run_slice(case, "b", tmp_path / "b", build=False)
    brief = json.loads(
        (ROOT / "examples" / case / "content-brief.json").read_text(encoding="utf-8")
    )
    overrides = brief["variants"]["b"].get("scoring_overrides") or {}
    assert [s["id"] for s in base["scoring"]] == [s["id"] for s in variant["scoring"]]
    assert [s["name"] for s in base["scoring"]] == [s["name"] for s in variant["scoring"]]
    effective_a = {s["id"]: s["weight"] for s in module.effective_scoring(brief, "a")}
    effective_b = {s["id"]: s["weight"] for s in module.effective_scoring(brief, "b")}
    for item_a, item_b in zip(base["scoring"], variant["scoring"], strict=True):
        assert item_a["weight"] == effective_a[item_a["id"]], item_a
        assert item_b["weight"] == effective_b[item_b["id"]], item_b
        if item_a["id"] not in overrides:
            assert item_a["weight"] == item_b["weight"], (item_a, item_b)

    kn_a, kn_b = base["key_numbers"], variant["key_numbers"]
    assert kn_a["start_date"] == kn_b["start_date"]
    assert kn_a["finish_date"] != kn_b["finish_date"]
    # 仅变参 payload_ops 直接命中的工作包允许数量/工期变化（BOQ 项经清单映射）。
    payload = json.loads(
        (ROOT / "examples" / case / "input.json").read_text(encoding="utf-8")
    )
    boq_to_wp = {
        wp.get("boq_item_id"): wp.get("work_package_id")
        for wp in payload.get("work_packages", [])
        if wp.get("boq_item_id")
    }
    allowed_wp: set[str] = set()
    for op in brief["variants"]["b"].get("payload_ops") or []:
        if op.get("work_package_id"):
            allowed_wp.add(str(op["work_package_id"]))
        if op.get("item_id") in boq_to_wp:
            allowed_wp.add(str(boq_to_wp[op["item_id"]]))
    assert set(kn_a["packages"]) == set(kn_b["packages"])
    for pid, pkg_a in kn_a["packages"].items():
        pkg_b = kn_b["packages"][pid]
        assert pkg_a["unit"] == pkg_b["unit"], pid
        if pid not in allowed_wp:
            assert pkg_a["quantity"] == pkg_b["quantity"], (case, pid, pkg_a, pkg_b)
            assert pkg_a["duration_days"] == pkg_b["duration_days"], (case, pid, pkg_a, pkg_b)
    allowed_units = {
        kn_a["packages"][pid]["unit"] for pid in allowed_wp if pid in kn_a["packages"]
    }
    for unit, value in kn_a["quantities_by_unit"].items():
        if unit not in allowed_units:
            assert kn_b["quantities_by_unit"][unit] == value, (case, unit)


@NEEDS_BUILD
def test_verify_detects_tampered_weight_and_matrix_pages(tmp_path) -> None:
    module = _load_script()
    summary = module.run_slice(
        "flow-hvac", "a", tmp_path / "p", build=True, pipeline=True
    )
    project = Path(summary["project"])
    brief = json.loads((project / "data" / "content-brief.json").read_text(encoding="utf-8"))
    docs = module.load_compiler_docs(project)
    scoring = module.effective_scoring(brief, "a")
    # 未篡改时（含管线产物）校验通过。
    module.verify(project, brief, docs, "a", scoring, True, pipeline=True)

    crit_path = project / "data" / "criteria.json"
    crit_original = crit_path.read_bytes()
    crit_data = json.loads(crit_original.decode("utf-8"))
    crit_data[0]["max_score"] = float(crit_data[0]["max_score"]) + 1
    crit_path.write_text(json.dumps(crit_data, ensure_ascii=False, indent=2), encoding="utf-8")
    with pytest.raises(AssertionError, match=r"criteria\.json.*SC-01.*max_score"):
        module.verify(project, brief, docs, "a", scoring, True, pipeline=True)
    crit_path.write_bytes(crit_original)

    matrix_path = project / "analysis" / "response-matrix.json"
    matrix_original = matrix_path.read_bytes()
    matrix_data = json.loads(matrix_original.decode("utf-8"))
    row = next(
        r for r in matrix_data["rows"] if r["kind"] == "criterion" and r["id"] == "SC-01"
    )
    row["pdf_pages"] = [*row["pdf_pages"], 999]
    matrix_path.write_text(
        json.dumps(matrix_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with pytest.raises(AssertionError, match=r"response-matrix\.json.*SC-01.*pdf_pages"):
        # 旧六参数签名也应自动比对已存在的管线产物。
        module.verify(project, brief, docs, "a", scoring, True)
    matrix_path.write_bytes(matrix_original)
    module.verify(project, brief, docs, "a", scoring, True, pipeline=True)
