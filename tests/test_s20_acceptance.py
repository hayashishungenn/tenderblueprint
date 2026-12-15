"""S20 独立样本验证与反例（三套合成案例金标准追溯/一致性/失效/隐私/交付）。

覆盖任务书 S20 验收表：
- 追溯：金标准强制项、否决项、评分项逐条匹配正文/图册/矩阵，缺项显式列示；
- 一致性：分值、数量、工期、分区、资源、交接逐项比对，故意注入错误须定位字段与页；
- 失效：补遗变更、证据驳回、来源删除、PDF 改动后旧结论哈希失效并重生成报告；
- 隐私：暗标测试标识植入正文/页眉页脚/附件名/元数据/文件名，图片文字列待审；
- 交付：草稿哈希清单可复核，缺签认正式导出 fail-closed 且原交付目录保持完整。

全部合成、脱敏数据；12 份草稿由现有 Typst 管线（run_content_slice）生成。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import struct
import subprocess
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "e2e" / "run_content_slice.py"
CASES = ("flow-hvac", "flow-building-renovation", "flow-building-general")
SOURCE_BY_CASE = {
    "flow-hvac": "src-s20-hvac",
    "flow-building-renovation": "src-s20-renovation",
    "flow-building-general": "src-s20-general",
}


def _load_script():
    spec = importlib.util.spec_from_file_location("run_content_slice_s20", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _typst_has_font(family: str) -> bool:
    exe = shutil.which("typst")
    if exe is None:
        return False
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


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _items(data: object) -> list:
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    assert isinstance(data, list), type(data)
    return data


def _golden(case: str) -> dict:
    return _read_json(ROOT / "examples" / case / "s20-golden.json")


def _brief(case: str) -> dict:
    return _read_json(ROOT / "examples" / case / "content-brief.json")


def _seed_golden_trace(project: Path, case: str, golden: dict) -> dict:
    """把金标准强制/否决项登记为已核实证据覆盖的要求，并关联内容块章节。"""
    source_id = SOURCE_BY_CASE[case]
    _write_json(
        project / "data" / "sources.json",
        [
            {
                "source_id": source_id,
                "path": f"input/{source_id}.txt",
                "type": "txt",
                "sha256": hashlib.sha256(f"s20-golden-source-{case}".encode()).hexdigest(),
                "page_count": 1,
                "status": "registered",
            }
        ],
    )
    evidence = []
    requirements = []
    for item in golden["requirements"]:
        ev_id = f"ev-{item['id']}"
        evidence.append(
            {
                "evidence_id": ev_id,
                "source_id": source_id,
                "locator": {"page": 1, "clause": item["id"]},
                "review_status": "verified",
            }
        )
        requirements.append(
            {
                "req_id": item["id"],
                "text": item["text"],
                "category": item["category"],
                "mandatory": True,
                "applicability": "applicable",
                "status": "addressed",
                "source_id": source_id,
                "locator": {"page": 1, "clause": item["id"]},
                "version": "1",
                "evidence_ids": [ev_id],
            }
        )
    _write_json(project / "data" / "evidence.json", evidence)
    _write_json(project / "data" / "requirements.json", requirements)
    blocks = _items(_read_json(project / "data" / "content_blocks.json"))
    for block in blocks:
        linked = {
            item["id"] for item in golden["requirements"] if block.get("chapter") in item["chapters"]
        }
        block["requirement_ids"] = sorted(set(block.get("requirement_ids") or []) | linked)
    _write_json(project / "data" / "content_blocks.json", blocks)
    return {"source_id": source_id, "evidence": evidence, "requirements": requirements}


def _chapter_files(project: Path) -> dict[str, tuple[str, str]]:
    """{chapter_id: (相对路径, 文本)}，按 document_config 章节顺序。"""
    result: dict[str, tuple[str, str]] = {}
    config_path = project / "data" / "document_config.json"
    if config_path.is_file():
        for chapter in _read_json(config_path).get("chapters") or []:
            rel = str(chapter.get("path") or "")
            path = project / rel
            if path.is_file():
                result[str(chapter.get("id"))] = (rel, path.read_text(encoding="utf-8"))
    if not result:
        for index, path in enumerate(sorted((project / "chapters").glob("*.typ")), 1):
            result[f"ch{index}"] = (f"chapters/{path.name}", path.read_text(encoding="utf-8"))
    return result


def _block_pages(project: Path) -> dict[str, list[int]]:
    path = project / "build" / "document" / "block-page-index.json"
    if not path.is_file():
        return {}
    pages: dict[str, list[int]] = {}
    for entry in _read_json(path):
        if not isinstance(entry, dict) or not entry.get("block_id"):
            continue
        found: list[int] = []
        for key in ("pages", "pdf_pages", "page"):
            value = entry.get(key)
            if isinstance(value, list):
                found.extend(p for p in value if isinstance(p, int) and not isinstance(p, bool))
            elif isinstance(value, int) and not isinstance(value, bool):
                found.append(value)
        if found:
            pages.setdefault(str(entry["block_id"]), set()).update(found)
    return {bid: sorted(values) for bid, values in pages.items()}


def _trace_failures(project: Path, case: str, golden: dict, variant: str) -> list[str]:
    """金标准逐条追溯检查；返回失败清单（空=全部匹配），每条定位字段与位置。"""
    module = _load_script()
    brief = _brief(case)
    scoring = module.effective_scoring(brief, variant)
    weight_by_id = {str(s["id"]): s["weight"] for s in scoring}
    failures: list[str] = []

    def fail(message: str) -> None:
        failures.append(message)

    chapters = _chapter_files(project)
    pages_dir = project / "pages"
    vis_text = (
        "\n".join(p.read_text(encoding="utf-8") for p in sorted(pages_dir.glob("*.typ")))
        if pages_dir.is_dir()
        else ""
    )
    doc_text = "\n".join(text for _rel, text in chapters.values())
    blocks = _items(_read_json(project / "data" / "content_blocks.json"))
    block_chapter = {str(b.get("block_id")): str(b.get("chapter") or "") for b in blocks}
    block_pages = _block_pages(project)

    def expected_pages_for(block_ids: list[str]) -> list[int]:
        return sorted({p for bid in block_ids for p in block_pages.get(bid, [])})

    def blocks_for_chapters(chapter_ids: list[str]) -> list[str]:
        return sorted(
            bid for bid, ch in block_chapter.items() if ch in set(chapter_ids)
        )

    # 分区一致性：金标准分区与物化输入逐项一致，且正文第1章/图册须出现分区名。
    flow_input = _read_json(project / "data" / "flow-input.json")
    actual_segments = [
        {"segment_id": s.get("segment_id"), "name": s.get("name")}
        for s in flow_input.get("segments") or []
    ]
    if actual_segments != golden["consistency"]["segments"]:
        fail(
            "consistency.segments field=segments "
            f"expected={golden['consistency']['segments']} actual={actual_segments} "
            "location=data/flow-input.json"
        )
    ch1_rel, ch1_text = chapters.get("ch1", ("chapters/01-overview.typ", ""))
    ch1_pages = expected_pages_for(blocks_for_chapters(["ch1"]))
    for seg in golden["consistency"]["segments"]:
        if seg["name"] not in ch1_text:
            fail(
                f"segment[{seg['segment_id']}] field=name expected={seg['name']!r} "
                f"location={ch1_rel} block_pages={ch1_pages}"
            )
        if seg["name"] not in vis_text:
            fail(
                f"segment[{seg['segment_id']}] field=name expected={seg['name']!r} "
                "location=pages/*.typ"
            )

    # 数值一致性（基线金标准）：完成日/工期/峰值/人日与编译结果一致。
    docs = module.load_compiler_docs(project)
    kn = module.key_numbers(docs, scoring)
    if variant == "a":
        expected = golden["consistency"]["expected_a"]
        for field in ("finish_date", "deadline_date"):
            if str(kn.get(field)) != str(expected.get(field)):
                fail(
                    f"consistency.{field} field={field} expected={expected.get(field)} "
                    f"actual={kn.get(field)} location=plans/flow.json"
                )
        for field in ("duration_workdays", "labor_peak", "scheduled_person_days", "man_days_nominal"):
            actual = kn.get(field)
            if actual is None or abs(float(actual) - float(expected[field])) > 0.01:
                fail(
                    f"consistency.{field} field={field} expected={expected[field]} "
                    f"actual={actual} location=plans/flow.json|plans/labor.json"
                )
    for label, text in (("正文", doc_text), ("图册", vis_text)):
        for field in ("finish_date", "deadline_date", "labor_peak_date"):
            value = kn.get(field)
            if value and str(value) not in text:
                fail(f"consistency.{field} field={field} value={value} location={label}")
        for field in ("duration_workdays", "labor_peak", "scheduled_person_days", "man_days_nominal"):
            value = kn.get(field)
            if value is not None and module.fmt_num(value) not in text:
                fail(f"consistency.{field} field={field} value={module.fmt_num(value)} location={label}")
    # 工作包数量与交接边须在对应章节出现（数量在第3章，交接在第4章）。
    ch3_rel, ch3_text = chapters.get("ch3", ("", ""))
    ch4_rel, ch4_text = chapters.get("ch4", ("", ""))
    for wp in docs["work_packages"].get("work_packages") or []:
        if wp.get("quantity") is not None and module.fmt_num(wp["quantity"]) not in ch3_text:
            fail(
                f"work_package[{wp.get('work_package_id')}] field=quantity "
                f"value={module.fmt_num(wp['quantity'])} location={ch3_rel}"
            )
    for edge in docs["handover"].get("edges") or []:
        for end in ("from_work_package_id", "to_work_package_id"):
            if str(edge.get(end)) not in ch4_text:
                fail(
                    f"handover[{edge.get('from_work_package_id')}->{edge.get('to_work_package_id')}] "
                    f"field={end} value={edge.get(end)} location={ch4_rel}"
                )

    # 矩阵与登记一致性。
    matrix_path = project / "analysis" / "response-matrix.json"
    if not matrix_path.is_file():
        fail("traceability field=response-matrix missing location=analysis/response-matrix.json")
        return failures
    matrix = _read_json(matrix_path)
    rows = {
        (str(r.get("kind")), str(r.get("id"))): r for r in matrix.get("rows") or [] if isinstance(r, dict)
    }
    requirements = {
        str(r.get("req_id")): r for r in _items(_read_json(project / "data" / "requirements.json"))
    }
    evidence = {
        str(e.get("evidence_id")): e for e in _items(_read_json(project / "data" / "evidence.json"))
    }
    sources = {
        str(s.get("source_id")): s for s in _items(_read_json(project / "data" / "sources.json"))
    }
    criteria = {
        str(c.get("criterion_id")): c for c in _items(_read_json(project / "data" / "criteria.json"))
    }

    for item in golden["requirements"]:
        rid = item["id"]
        row = rows.get(("requirement", rid))
        if row is None:
            fail(f"{rid} field=matrix_row missing location=analysis/response-matrix.json")
            continue
        if row.get("covered") is not True:
            fail(f"{rid} field=covered expected=True actual={row.get('covered')} location=analysis/response-matrix.json")
        if row.get("evidence_complete") is not True:
            fail(f"{rid} field=evidence_complete expected=True actual={row.get('evidence_complete')} location=analysis/response-matrix.json")
        expected_blocks = blocks_for_chapters(item["chapters"])
        if sorted(row.get("content_blocks") or []) != expected_blocks:
            fail(
                f"{rid} field=content_blocks expected={expected_blocks} "
                f"actual={sorted(row.get('content_blocks') or [])} location=analysis/response-matrix.json"
            )
        expected_pages = expected_pages_for(expected_blocks)
        if list(row.get("pdf_pages") or []) != expected_pages:
            fail(
                f"{rid} field=pdf_pages expected={expected_pages} actual={row.get('pdf_pages')} "
                "location=analysis/response-matrix.json"
            )
        req = requirements.get(rid) or {}
        if req.get("superseded_by"):
            fail(f"{rid} field=superseded_by value={req.get('superseded_by')} location=data/requirements.json")
        if req.get("status") == "missing_source":
            fail(f"{rid} field=status value=missing_source location=data/requirements.json")
        for ev_id in req.get("evidence_ids") or []:
            ev = evidence.get(str(ev_id))
            if ev is None:
                fail(f"{rid} field=evidence[{ev_id}] missing location=data/evidence.json")
                continue
            source = sources.get(str(ev.get("source_id") or ""))
            if source is None or source.get("status") in ("missing", "unparseable"):
                fail(
                    f"{rid} field=evidence_source source_id={ev.get('source_id')} "
                    "missing_or_unusable location=data/sources.json"
                )
        chapter_texts = {ch: chapters.get(ch, ("", "")) for ch in item["chapters"]}
        combined = "\n".join(text for _rel, text in chapter_texts.values())
        locations = ",".join(rel for rel, _text in chapter_texts.values())
        for keyword in item["keywords"]:
            if keyword not in combined:
                fail(f"{rid} field=keyword[{keyword}] missing location={locations}")
        for ch, (rel, text) in chapter_texts.items():
            if not any(keyword in text for keyword in item["keywords"]):
                fail(f"{rid} field=chapter_keyword[{ch}] no_golden_keyword location={rel}")

    without_evidence = {str(s) for s in matrix.get("criteria_without_evidence") or []}
    for gscoring in golden["scoring"]:
        sid = gscoring["id"]
        brief_item = next((s for s in scoring if str(s["id"]) == sid), None)
        if brief_item is None:
            fail(f"{sid} field=scoring_item missing location=content-brief.json")
            continue
        crit = criteria.get(sid) or {}
        if crit.get("max_score") is None or abs(float(crit["max_score"]) - float(weight_by_id[sid])) > 1e-9:
            fail(
                f"{sid} field=criteria.max_score expected={weight_by_id[sid]} "
                f"actual={crit.get('max_score')} location=data/criteria.json"
            )
        row = rows.get(("criterion", sid))
        if row is None:
            fail(f"{sid} field=matrix_row missing location=analysis/response-matrix.json")
            continue
        if row.get("max_score") is None or abs(float(row["max_score"]) - float(weight_by_id[sid])) > 1e-9:
            fail(
                f"{sid} field=max_score expected={weight_by_id[sid]} actual={row.get('max_score')} "
                "location=analysis/response-matrix.json"
            )
        linked_blocks = sorted(
            str(b.get("block_id"))
            for b in blocks
            if sid in {str(c) for c in (b.get("criterion_ids") or [])}
        )
        golden_blocks = blocks_for_chapters(gscoring["chapters"])
        if linked_blocks != golden_blocks:
            fail(
                f"{sid} field=content_blocks expected={golden_blocks} actual={linked_blocks} "
                "location=data/content_blocks.json"
            )
        expected_pages = expected_pages_for(linked_blocks)
        if list(row.get("pdf_pages") or []) != expected_pages:
            fail(
                f"{sid} field=pdf_pages expected={expected_pages} actual={row.get('pdf_pages')} "
                "location=analysis/response-matrix.json"
            )
        for label, text in (("正文", doc_text), ("图册", vis_text)):
            if str(brief_item["name"]) not in text:
                fail(f"{sid} field=name value={brief_item['name']} location={label}")
            needle = f"{module.fmt_num(brief_item['weight'])} 分"
            if needle not in text:
                fail(f"{sid} field=weight value={needle} location={label}")
        # 合成草稿无真实评分证据：必须显式列为无证据，不得假装已覆盖。
        if sid not in without_evidence:
            fail(f"{sid} field=criteria_without_evidence missing_from_list location=analysis/response-matrix.json")
    return failures


# ---------------------------------------------------------------------------
# 结构与夹具（快速，不构建 PDF）
# ---------------------------------------------------------------------------


def test_s20_golden_structure_all_cases() -> None:
    for case in CASES:
        golden = _golden(case)
        brief = _brief(case)
        payload = _read_json(ROOT / "examples" / case / "input.json")
        expected = _read_json(ROOT / "examples" / case / "expected.json")
        assert golden["schema"] == "s20-golden/1" and golden["synthetic"] is True, case
        assert golden["bid_mode_expected"] == brief["bid_mode"], case
        kinds = [item["kind"] for item in golden["requirements"]]
        assert kinds.count("mandatory") >= 3 and kinds.count("disqualify") >= 2, case
        ids = [item["id"] for item in golden["requirements"]]
        assert len(set(ids)) == len(ids), case
        assert len({item["text"] for item in golden["requirements"]}) == len(ids), case
        chapter_ids = {c["id"] for c in brief["chapters"]}
        for item in golden["requirements"]:
            assert item["category"] in ("MAND", "DISQ"), item
            assert set(item["chapters"]) <= chapter_ids and item["chapters"], item
            assert item["keywords"] and all(item["keywords"]), item
            assert len(item["text"]) >= 20, item
        brief_scoring_ids = {str(s["id"]) for s in brief["scoring_items"]}
        assert {s["id"] for s in golden["scoring"]} == brief_scoring_ids, case
        for item in golden["scoring"]:
            assert set(item["chapters"]) <= chapter_ids and item["chapters"], item
        assert golden["consistency"]["segments"] == [
            {"segment_id": s["segment_id"], "name": s["name"]} for s in payload["segments"]
        ], case
        exp_a = golden["consistency"]["expected_a"]
        assert exp_a["finish_date"] == expected["project_finish_date"], case
        assert exp_a["duration_workdays"] == expected["project_duration_workdays"], case
        assert float(exp_a["labor_peak"]) == float(expected["labor_peak"]), case
        assert float(exp_a["scheduled_person_days"]) == float(expected["scheduled_person_days_total"]), case
        assert abs(float(exp_a["man_days_nominal"]) - float(expected["man_days_nominal_total"])) < 0.01, case


def test_s20_addendum_fixture_shape() -> None:
    fixture = _read_json(ROOT / "examples" / "flow-hvac" / "s20-addendum.json")
    golden = _golden("flow-hvac")
    assert fixture["synthetic"] is True and fixture["case_id"] == "flow-hvac"
    assert {e["action"] for e in fixture["entries"]} == {"replace", "delete"}
    golden_ids = {item["id"] for item in golden["requirements"]}
    page_texts = {p["page"]: p["text"] for p in fixture["source"]["pages"]}
    for entry in fixture["entries"]:
        target = entry.get("base_requirement_id") or entry.get("supersedes")
        assert target in golden_ids, entry
        assert entry["excerpt"] in page_texts[entry["locator"]["page"]], entry


def test_s20_qualification_commercial_checklist_and_personnel_plan(tmp_path) -> None:
    from tenderblueprint.requirements.personnel import build_personnel_plan
    from tenderblueprint.workflow.state import init_project

    fixture = _read_json(
        ROOT / "examples" / "flow-building-general" / "qualification-commercial.json"
    )
    assert fixture["synthetic"] is True
    checklist = fixture["commercial_checklist"]
    assert len({c["item_id"] for c in checklist}) == len(checklist)
    for item in checklist:
        assert item["status"] in ("synthetic_present", "synthetic_missing"), item
        assert item["validity_basis"].strip(), item
        assert "合成" in item["document_type"], item
    missing = sorted(c["item_id"] for c in checklist if c["status"] == "synthetic_missing")
    assert missing == sorted(fixture["expected_missing"]) == ["QC-C04"]
    for person in fixture["persons"]:
        assert person["name"].startswith("合成人员"), person
        for cert in person["certificates"]:
            assert cert["number"].startswith("SYN-CERT-"), cert

    project = tmp_path / "qual"
    init_project(project, name="S20 资格商务核对")
    _write_json(
        project / "data" / "sources.json",
        [
            {
                "source_id": fixture["source_id"],
                "path": "input/src-s20-general.txt",
                "type": "txt",
                "sha256": hashlib.sha256(b"s20-qual").hexdigest(),
                "page_count": 1,
                "status": "registered",
            }
        ],
    )
    _write_json(project / "data" / "personnel_requirements.json", fixture["personnel_requirements"])
    _write_json(project / "data" / "persons.json", fixture["persons"])
    _write_json(project / "data" / "evidence.json", fixture["evidence"])
    report = build_personnel_plan(project, base_date=fixture["base_date"], anonymize=True)
    assert report["blockers"] is False, report["issues"]
    assert all(row["valid"] == row["headcount"] and row["gap"] == 0 for row in report["rows"])
    public_text = (project / "plans" / "personnel-matrix-public.json").read_text(encoding="utf-8")
    assert "合成人员甲" not in public_text and "SYN-CERT-G01" not in public_text

    # 过期证书不得计为合格，缺口须显式列示并阻断。
    persons = _read_json(project / "data" / "persons.json")
    persons[0]["certificates"][0]["expiry"] = "2025-01-01"
    _write_json(project / "data" / "persons.json", persons)
    expired = build_personnel_plan(project, base_date=fixture["base_date"])
    assert expired["blockers"] is True
    codes = {issue["code"] for issue in expired["issues"]}
    assert {"certificate_expired", "position_gap"} <= codes
    assert expired["rows"][0]["gap"] == 1 and expired["rows"][0]["valid"] == 0


# ---------------------------------------------------------------------------
# 失效：补遗 / 证据驳回 / 来源删除（快速，无 PDF 构建）
# ---------------------------------------------------------------------------


def _seed_addendum_project(project: Path) -> tuple[dict, dict]:
    from tenderblueprint.workflow.state import init_project

    fixture = _read_json(ROOT / "examples" / "flow-hvac" / "s20-addendum.json")
    golden = _golden("flow-hvac")
    init_project(project, name="S20 补遗失效")
    source = fixture["source"]
    _write_json(
        project / "data" / "sources.json",
        [
            {
                "source_id": source["source_id"],
                "path": source["path"],
                "type": source["type"],
                "sha256": hashlib.sha256(b"s20-addendum-source").hexdigest(),
                "page_count": source["page_count"],
                "status": "registered",
            }
        ],
    )
    pages = []
    for page in source["pages"]:
        rel = project / "analysis" / "text" / source["source_id"] / f"p{page['page']:04d}.txt"
        rel.parent.mkdir(parents=True, exist_ok=True)
        rel.write_text(page["text"], encoding="utf-8")
        pages.append(
            {"page": page["page"], "chars": len(page["text"]), "text_path": rel.relative_to(project).as_posix()}
        )
    _write_json(
        project / "analysis" / "index.json",
        {"sources": [{"source_id": source["source_id"], "page_count": source["page_count"], "pages": pages}]},
    )
    _write_json(
        project / "data" / "requirements.json",
        [
            {
                "req_id": item["id"],
                "text": item["text"],
                "category": item["category"],
                "mandatory": True,
                "applicability": "applicable",
                "status": "addressed",
                "source_id": source["source_id"],
                "locator": {"page": 1, "clause": item["id"]},
                "version": "1",
                "evidence_ids": [f"ev-{item['id']}"],
            }
            for item in golden["requirements"]
        ],
    )
    _write_json(
        project / "data" / "evidence.json",
        [
            {
                "evidence_id": f"ev-{item['id']}",
                "source_id": source["source_id"],
                "locator": {"page": 1},
                "review_status": "verified",
            }
            for item in golden["requirements"]
        ],
    )
    blocks = []
    block_index = []
    for index in range(1, 9):
        chapter = f"ch{index}"
        blocks.append(
            {
                "block_id": f"s20-block-{chapter}",
                "chapter": chapter,
                "status": "draft",
                "requirement_ids": [
                    item["id"] for item in golden["requirements"] if chapter in item["chapters"]
                ],
                "criterion_ids": [],
            }
        )
        block_index.append({"block_id": f"s20-block-{chapter}", "page": index, "pages": [index]})
    _write_json(project / "data" / "content_blocks.json", blocks)
    _write_json(project / "build" / "document" / "block-page-index.json", block_index)
    return fixture, golden


def test_s20_addendum_change_invalidates_old_matrix(tmp_path) -> None:
    from tenderblueprint.requirements.addendum import apply_addendums
    from tenderblueprint.requirements.matrix import build_response_matrix

    project = tmp_path / "proj"
    fixture, _golden_data = _seed_addendum_project(project)
    before = build_response_matrix(project)
    assert before["summary"]["mandatory_covered"] == before["summary"]["mandatory_total"] == 5
    old_req_hash = before["input_sha256"]["requirements.json"]
    old_ev_hash = before["input_sha256"]["evidence.json"]

    batch_path = tmp_path / "s20-addendum-batch.json"
    _write_json(
        batch_path,
        {"batch": "s20-hvac", "source_id": fixture["source"]["source_id"], "addendums": fixture["entries"]},
    )
    report = apply_addendums(project, batch_path, commit=True)
    assert report["counts"]["verified"] == 2
    assert report["counts"]["replace"] == 1 and report["counts"]["delete"] == 1
    # 旧矩阵结论已失效：登记文件哈希与旧矩阵绑定不一致，不得沿用旧结论。
    assert _sha256(project / "data" / "requirements.json") != old_req_hash
    assert _sha256(project / "data" / "evidence.json") != old_ev_hash

    requirements = {r["req_id"]: r for r in _items(_read_json(project / "data" / "requirements.json"))}
    replace_entry = next(e for e in report["entries"] if e["action"] == "replace")
    delete_entry = next(e for e in report["entries"] if e["action"] == "delete")
    new_req_id = replace_entry["new_req_id"]
    assert requirements["S20-HV-M03"]["superseded_by"] == new_req_id
    assert requirements[new_req_id]["supersedes"] == "S20-HV-M03"
    assert requirements[new_req_id]["version"] == "2"
    assert requirements["S20-HV-D02"]["status"] == "missing_source"
    assert requirements["S20-HV-D02"]["deleted_by_addendum"] == delete_entry["addendum_id"]
    conflicts = _items(_read_json(project / "data" / "conflicts.json"))
    assert any(
        "S20-HV-D02" in (c.get("requirement_ids") or []) and c.get("status") == "open"
        for c in conflicts
    )

    after = build_response_matrix(project)
    assert after["input_sha256"]["requirements.json"] == _sha256(project / "data" / "requirements.json")
    rows = {str(r.get("id")): r for r in after["rows"]}
    assert new_req_id in rows
    assert rows[new_req_id]["covered"] is False  # 新要求未关联内容块，不得继承旧覆盖
    assert rows["S20-HV-D02"]["status"] == "missing_source"
    assert "S20-HV-D02" in {d["req_id"] for d in after.get("open_disq") or []}
    assert after["summary"]["open_conflicts"] >= 1


def test_s20_evidence_rejection_and_source_deletion_invalidate(tmp_path) -> None:
    from tenderblueprint.evaluation.report import build_scoring_report
    from tenderblueprint.requirements.matrix import build_response_matrix

    module = _load_script()
    golden = _golden("flow-building-general")

    # 证据驳回：旧矩阵哈希失效，重建后强制覆盖下降、驳回证据分列。
    project_a = tmp_path / "evidence-reject"
    module.run_slice("flow-building-general", "a", project_a, build=False)
    _seed_golden_trace(project_a, "flow-building-general", golden)
    before = build_response_matrix(project_a)
    assert before["summary"]["mandatory_covered"] == 5
    old_ev_hash = before["input_sha256"]["evidence.json"]
    evidence = _read_json(project_a / "data" / "evidence.json")
    for item in evidence:
        if item["evidence_id"] == "ev-S20-GN-M01":
            item["review_status"] = "rejected"
    _write_json(project_a / "data" / "evidence.json", evidence)
    assert _sha256(project_a / "data" / "evidence.json") != old_ev_hash
    after = build_response_matrix(project_a)
    assert after["summary"]["evidence_rejected"] == 1
    assert "ev-S20-GN-M01" in [str(e) for e in after.get("evidence_rejected") or []]
    assert after["summary"]["mandatory_covered"] == 4
    assert "S20-GN-M01" in {u["req_id"] for u in after.get("unaddressed_mandatory") or []}

    # 来源删除：旧评分报告 sources 哈希失效；金标准追溯须指出证据来源缺失。
    project_b = tmp_path / "source-delete"
    module.run_slice("flow-building-general", "a", project_b, build=False)
    _seed_golden_trace(project_b, "flow-building-general", golden)
    build_response_matrix(project_b)
    scoring_before = build_scoring_report(project_b)
    old_sources_hash = scoring_before["input_sha256"]["sources.json"]
    assert old_sources_hash == _sha256(project_b / "data" / "sources.json")
    _write_json(project_b / "data" / "sources.json", [])
    assert _sha256(project_b / "data" / "sources.json") != old_sources_hash
    failures = _trace_failures(project_b, "flow-building-general", golden, "a")
    assert any("field=evidence_source" in failure for failure in failures), failures
    scoring_after = build_scoring_report(project_b)
    assert scoring_after["input_sha256"]["sources.json"] == _sha256(project_b / "data" / "sources.json")
    assert scoring_after["input_sha256"]["sources.json"] != old_sources_hash


# ---------------------------------------------------------------------------
# 双模式构建：12 份草稿与金标准追溯（真实 Typst）
# ---------------------------------------------------------------------------


@NEEDS_BUILD
def test_s20_twelve_drafts_traceability_and_draft_hashes(tmp_path) -> None:
    from tenderblueprint.requirements.matrix import build_response_matrix

    module = _load_script()
    summaries: dict[tuple[str, str], dict] = {}
    for case in CASES:
        golden = _golden(case)
        for variant in ("a", "b"):
            summary = module.run_slice(
                case, variant, tmp_path / f"{case}-{variant}", build=True, pipeline=True
            )
            summaries[(case, variant)] = summary
            project = Path(summary["project"])
            assert summary["synthetic"] is True and summary["draft"] is True
            assert summary["bid_mode"] == golden["bid_mode_expected"], (case, variant)
            for config_name in ("document_config.json", "visual_config.json"):
                config = _read_json(project / "data" / config_name)
                assert config["bid_mode"] == golden["bid_mode_expected"], (case, variant, config_name)
            doc_pages = summary["document"]["pages"]
            vis_pages = summary["visual"]["pages"]
            assert 12 <= doc_pages <= 20, (case, variant, doc_pages)
            assert 10 <= vis_pages <= 14, (case, variant, vis_pages)
            assert vis_pages == 12, (case, variant, vis_pages)
            assert [s["exit"] for s in summary["pipeline"]["steps"]] == [0, 0, 0, 0]
            assert summary["pipeline"]["draft"] is True
            for file_info in summary["pipeline"]["files"]:
                delivered = project / "deliverables" / "draft" / file_info["output"]
                assert delivered.is_file(), delivered
                assert _sha256(delivered) == file_info["sha256"], file_info
                expected_pages = doc_pages if file_info["kind"] == "document" else vis_pages
                assert file_info["pages"] == expected_pages, file_info
            # 金标准追溯：登记强制/否决项后重建矩阵，逐条须无失败。
            _seed_golden_trace(project, case, golden)
            build_response_matrix(project)
            failures = _trace_failures(project, case, golden, variant)
            assert failures == [], (case, variant, failures)
    for case in CASES:
        assert summaries[(case, "a")]["key_numbers"]["finish_date"] != summaries[(case, "b")][
            "key_numbers"
        ]["finish_date"], case


@NEEDS_BUILD
def test_s20_consistency_injections_locate_field_and_page(tmp_path) -> None:
    from tenderblueprint.requirements.matrix import build_response_matrix

    module = _load_script()
    case = "flow-building-general"
    golden = _golden(case)
    summary = module.run_slice(case, "a", tmp_path / "p", build=True)
    project = Path(summary["project"])
    _seed_golden_trace(project, case, golden)
    build_response_matrix(project)
    brief = _read_json(project / "data" / "content-brief.json")
    docs = module.load_compiler_docs(project)
    scoring = module.effective_scoring(brief, "a")
    module.verify(project, brief, docs, "a", scoring, True)
    assert _trace_failures(project, case, golden, "a") == []

    # 注入 1：篡改 criteria 权重 -> 定位 data/criteria.json 字段 SC-01.max_score。
    crit_path = project / "data" / "criteria.json"
    crit_original = crit_path.read_bytes()
    crit_data = json.loads(crit_original.decode("utf-8"))
    crit_data[0]["max_score"] = float(crit_data[0]["max_score"]) + 1
    crit_path.write_text(json.dumps(crit_data, ensure_ascii=False, indent=2), encoding="utf-8")
    with pytest.raises(AssertionError, match=r"criteria\.json.*SC-01.*max_score"):
        module.verify(project, brief, docs, "a", scoring, True)
    failures = _trace_failures(project, case, golden, "a")
    assert any("SC-01" in f and "criteria.max_score" in f for f in failures), failures
    crit_path.write_bytes(crit_original)

    # 注入 2：篡改矩阵页码 -> 定位 response-matrix.json 行 SC-01.pdf_pages 与期望页。
    matrix_path = project / "analysis" / "response-matrix.json"
    matrix_original = matrix_path.read_bytes()
    matrix_data = json.loads(matrix_original.decode("utf-8"))
    row = next(r for r in matrix_data["rows"] if r["kind"] == "criterion" and r["id"] == "SC-01")
    row["pdf_pages"] = [*row["pdf_pages"], 999]
    matrix_path.write_text(json.dumps(matrix_data, ensure_ascii=False, indent=2), encoding="utf-8")
    with pytest.raises(AssertionError, match=r"response-matrix\.json.*SC-01.*pdf_pages"):
        module.verify(project, brief, docs, "a", scoring, True)
    failures = _trace_failures(project, case, golden, "a")
    assert any("SC-01" in f and "pdf_pages" in f and "999" in f for f in failures), failures
    matrix_path.write_bytes(matrix_original)

    # 注入 3：篡改正文分区名 -> 定位施工段字段与第1章输出页（块页码）。
    overview = project / "chapters" / "01-overview.typ"
    overview_original = overview.read_text(encoding="utf-8")
    assert "一号楼施工区" in overview_original
    overview.write_text(
        overview_original.replace("一号楼施工区", "篡改区名"), encoding="utf-8", newline="\n"
    )
    failures = _trace_failures(project, case, golden, "a")
    assert any(
        "segment[GA]" in f and "01-overview.typ" in f and "block_pages=" in f for f in failures
    ), failures
    overview.write_text(overview_original, encoding="utf-8", newline="\n")
    assert _trace_failures(project, case, golden, "a") == []


# ---------------------------------------------------------------------------
# 隐私：暗标测试标识多位置植入（真实 Typst 小样 + pypdf 改写）
# ---------------------------------------------------------------------------


def _write_tiny_png(path: Path) -> None:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00\xff\x00\x00\xff\x00\x00" for _ in range(2))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


def _compile_typ(typ_path: Path, pdf_path: Path) -> None:
    subprocess.run(
        ["typst", "compile", str(typ_path), str(pdf_path)],
        check=True,
        capture_output=True,
        timeout=120,
    )


@NEEDS_BUILD
def test_s20_privacy_planted_identity_all_locations(tmp_path) -> None:
    from tenderblueprint.quality.anonymity import scan_anonymity
    from tenderblueprint.workflow.state import init_project

    pypdf = pytest.importorskip("pypdf")
    project = tmp_path / "anon"
    init_project(project, name="S20 暗标隐私")
    terms = [
        "S20TESTBODY",
        "S20TESTHEADER",
        "S20TESTFOOTER",
        "S20TESTMETA",
        "S20TESTATTACH",
        "S20TESTFILE",
    ]
    _write_json(
        project / "data" / "anonymity_terms.json",
        [{"term": term, "category": "custom", "severity": "P0"} for term in terms],
    )
    work = tmp_path / "work"
    work.mkdir()
    _write_tiny_png(work / "synthetic.png")
    typ = work / "planted.typ"
    typ.write_text(
        '#set page(paper: "a4", header: [页眉 S20TESTHEADER], '
        'footer: [页脚 S20TESTFOOTER], margin: 2cm)\n'
        '#set text(font: ("SimSun",), lang: "zh")\n'
        "正文测试标识 S20TESTBODY\n\n"
        '#image("synthetic.png", width: 1cm)\n',
        encoding="utf-8",
    )
    raw_pdf = work / "raw.pdf"
    _compile_typ(typ, raw_pdf)
    planted = work / "S20TESTFILE-planted.pdf"
    reader = pypdf.PdfReader(str(raw_pdf))
    writer = pypdf.PdfWriter()
    writer.append(reader)
    writer.add_metadata({"/Author": "S20TESTMETA", "/Title": "合成暗标测试"})
    writer.add_attachment("S20TESTATTACH.txt", "附件正文 S20TESTATTACH".encode("utf-8"))
    with planted.open("wb") as fh:
        writer.write(fh)

    report = scan_anonymity(project, pdf_paths=[planted])
    hits = report["files"][0]["hits"]
    hit_terms = {h["term"] for h in hits}
    assert set(terms) <= hit_terms, hits
    locations_by_term: dict[str, set[str]] = {}
    for hit in hits:
        locations_by_term.setdefault(hit["term"], set()).add(hit["location"])
    for term in ("S20TESTBODY", "S20TESTHEADER", "S20TESTFOOTER"):
        assert "页面文本" in locations_by_term[term], (term, hits)
    assert "元数据" in locations_by_term["S20TESTMETA"]
    assert "附件名称" in locations_by_term["S20TESTATTACH"]
    assert any(loc.startswith("附件内容") for loc in locations_by_term["S20TESTATTACH"])
    assert "文件名" in locations_by_term["S20TESTFILE"]
    unknowns = report["files"][0]["unknowns"]
    assert any(u.get("kind") == "image_unscanned" and u.get("page") == 1 for u in unknowns), unknowns
    assert report["files"][0]["complete"] is False
    assert report["summary"]["P0"] >= len(terms)

    clean_typ = work / "clean.typ"
    clean_typ.write_text(
        '#set page(paper: "a4", margin: 2cm)\n'
        '#set text(font: ("SimSun",), lang: "zh")\n'
        "合成正文无测试标识\n",
        encoding="utf-8",
    )
    clean_pdf = work / "clean.pdf"
    _compile_typ(clean_typ, clean_pdf)
    clean_report = scan_anonymity(project, pdf_paths=[clean_pdf])
    assert clean_report["files"][0]["hit_count"] == 0
    assert clean_report["files"][0]["unknowns"] == []
    assert clean_report["files"][0]["complete"] is True


@NEEDS_BUILD
def test_s20_anonymous_case_bid_mode_enforced(tmp_path) -> None:
    module = _load_script()
    summary = module.run_slice(
        "flow-building-renovation", "a", tmp_path / "anon-case", build=True, pipeline=True
    )
    project = Path(summary["project"])
    assert summary["bid_mode"] == "anonymous"
    for config_name in ("document_config.json", "visual_config.json"):
        assert _read_json(project / "data" / config_name)["bid_mode"] == "anonymous"
    # 缺失 bid_mode 须 fail-closed（正式导出入口），不得默认明标放行。
    from tenderblueprint.quality.export import ExportError, export_project

    config_path = project / "data" / "document_config.json"
    config = _read_json(config_path)
    del config["bid_mode"]
    _write_json(config_path, config)
    with pytest.raises(ExportError) as exc:
        export_project(project, include_visual=True)
    assert exc.value.code == "bid_mode_missing"


# ---------------------------------------------------------------------------
# 交付：草稿哈希清单 + 缺签认正式导出失败且原目录完整 + PDF 改动失效
# ---------------------------------------------------------------------------


def _snapshot_tree(root: Path) -> dict[str, bytes]:
    if not root.exists():
        return {}
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@NEEDS_BUILD
def test_s20_delivery_draft_hash_formal_failclosed_and_pdf_change(tmp_path) -> None:
    from tenderblueprint.quality.export import ExportError, export_project

    module = _load_script()
    summary = module.run_slice(
        "flow-building-general", "a", tmp_path / "delivery", build=True, pipeline=True
    )
    project = Path(summary["project"])
    manifest = summary["pipeline"]
    for file_info in manifest["files"]:
        delivered = project / "deliverables" / "draft" / file_info["output"]
        assert _sha256(delivered) == file_info["sha256"]

    public = project / "deliverables" / "public"
    public.mkdir(parents=True, exist_ok=True)
    _write_json(public / "manifest.json", {"sentinel": "keep-public"})
    (public / "sentinel.pdf").write_bytes(b"keep-public-bytes")
    before = _snapshot_tree(public)

    with pytest.raises(ExportError):
        export_project(project, include_visual=True)
    assert _snapshot_tree(public) == before
    assert not list((project / "deliverables").glob(".public-staging-*"))

    # PDF 改动后旧预筛结论失效：重跑 review 后预筛绑定新 PDF SHA。
    pytest.importorskip("pypdfium2")
    from tenderblueprint.evaluation.review import build_review_plan

    prescreen_path = project / "review" / "machine-prescreen.json"
    old_prescreen = _read_json(prescreen_path)
    old_sha = old_prescreen["pdf_sha256"]
    document_pdf = project / "build" / "document" / "main.pdf"
    assert old_sha == _sha256(document_pdf)
    work = tmp_path / "changed"
    work.mkdir()
    typ = work / "changed.typ"
    typ.write_text(
        '#set page(paper: "a4", margin: 2cm)\n'
        '#set text(font: ("SimSun",), lang: "zh")\n'
        "合成变更页（S20 交付失效演练）\n",
        encoding="utf-8",
    )
    _compile_typ(typ, document_pdf)
    assert _sha256(document_pdf) != old_sha
    assert _read_json(prescreen_path)["pdf_sha256"] == old_sha  # 旧报告仍是旧哈希，未静默沿用
    build_review_plan(project)
    new_prescreen = _read_json(prescreen_path)
    assert new_prescreen["pdf_sha256"] == _sha256(document_pdf)
    assert new_prescreen["pdf_sha256"] != old_sha
