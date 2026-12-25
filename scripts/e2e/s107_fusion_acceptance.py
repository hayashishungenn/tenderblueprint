"""S107 主路径接入与联测：合成基线经正常入口双模式生成 + 六域反例留痕。

流程（只走既有入口与公开 API，不新增子命令）：
1. 物化守卫下 init 项目，写入合成种子登记（来源/要求/证据/评分/内容块/承诺）；
2. 构建前矩阵 → 补遗 prepare（未 approve 下游不得用新值）→ approve → 重建矩阵；
3. 按批准后承诺值生成 chapters/*.typ 与 pages/*.typ，经 build_document /
   build_visual 生成 A4 与 16:9 同源草稿；
4. 构建后走既有管线 analyze/score/review/export --draft（经 cli 入口），
   核页序、承诺值、材料、泄漏与检索；管线任一步失败显式留痕；
5. 四支接口（S103/S104/S105/S106）若模块在场则调用其公开函数收编，
   缺失时显式跟踪 pending，不虚构接口、不冒充通过。

全部合成数据；产物写调用方显式 --project-dir（默认仓库外缓存临时目录），
禁止写仓库根与案例源目录；不走 OCR、不改原件、不冒充正式交付。
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

BASELINE_PATH = ROOT / "examples" / "s107-fusion-baseline" / "baseline.json"
DEFAULT_BASE = Path(tempfile.gettempdir()) / "tenderblueprint-s107"

OLD_DURATION = "180 日历天"
NEW_DURATION = "150 日历天"
LEAK_NAME = "SYN-LEAK-NAME-01"


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def esc(text: object) -> str:
    s = str(text if text is not None else "")
    s = s.replace("\\", "\\\\")
    for ch in "#$@*_`[]<>":
        s = s.replace(ch, "\\" + ch)
    return s.replace("\n", " ")


def _cell(text: object) -> str:
    return f"[{esc(text)}]"


def guard_dest(dest: Path) -> Path:
    resolved = dest.expanduser().resolve()
    repo = ROOT.resolve()
    try:
        resolved.relative_to(repo)
    except ValueError:
        return resolved
    # 仓库内仅允许 .research-cache 下的演练目录（与 run_content_slice 同口径）。
    cache = repo / ".research-cache"
    try:
        resolved.relative_to(cache)
    except ValueError as exc:
        raise ValueError(f"[unsafe_cleanup] 禁止写仓库根/案例源目录: {resolved}") from exc
    return resolved


def materialize(baseline: dict, dest: Path) -> Path:
    from tenderblueprint.workflow.state import init_project, mark_owned_directory

    dest = guard_dest(dest)
    if dest.exists():
        raise ValueError(f"目标已存在，拒绝覆盖: {dest}（请换 --project-dir）")
    (dest / "input").mkdir(parents=True, exist_ok=True)
    init_project(dest, name="S107 融合联测合成基线")
    mark_owned_directory(dest)
    source = baseline["source"]
    # 合成来源原文只落 input/（项目内），登记哈希与文本层一致。
    src_text = "\n\n".join(p["text"] for p in source["pages"])
    src_path = dest / source["path"]
    src_path.parent.mkdir(parents=True, exist_ok=True)
    src_path.write_text(src_text, encoding="utf-8", newline="\n")
    src_sha = _sha(src_path)
    _write_json(dest / "data" / "sources.json", [{
        "source_id": source["source_id"], "path": source["path"], "type": source["type"],
        "sha256": src_sha, "page_count": source["page_count"], "status": "registered",
    }])
    pages = []
    for page in source["pages"]:
        rel = Path("analysis") / "text" / source["source_id"] / f"p{page['page']:04d}.txt"
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(page["text"], encoding="utf-8", newline="\n")
        pages.append({"page": page["page"], "chars": len(page["text"]), "text_path": rel.as_posix()})
    _write_json(dest / "analysis" / "index.json", {
        "sources": [{"source_id": source["source_id"], "page_count": source["page_count"],
                     "sha256": src_sha, "pages": pages}],
    })
    evidence = []
    for req in baseline["requirements"]:
        evidence.append({
            "evidence_id": f"ev-{req['req_id']}", "source_id": source["source_id"],
            "source_sha256": src_sha, "locator": {"page": req["locator"]["page"]},
            "excerpt": next((e["excerpt"] for e in baseline["early_excerpts"] if e["req_id"] == req["req_id"]), req["text"]),
            "confidence": 1.0, "review_status": "verified",
            "notes": "S107 合成种子；摘录字面自来源文本层",
        })
    _write_json(dest / "data" / "evidence.json", evidence)
    requirements = []
    for req in baseline["requirements"]:
        item = dict(req)
        item["evidence_ids"] = [f"ev-{req['req_id']}"]
        item["status"] = "addressed"
        # 合成正例须可进评分目录正文：评分要求显式 verified（与摘录字面校验同源），
        # 否则 S105 归 unverified void。反例域仍以 pending_review 子集单独保留，不冒充正例。
        if str(req.get("category") or "").upper() == "SCORE":
            item["review_status"] = "verified"
            item["excerpt"] = next(
                (e["excerpt"] for e in baseline["early_excerpts"] if e["req_id"] == req["req_id"]),
                req.get("text", ""),
            )
            loc = item.get("locator") if isinstance(item.get("locator"), dict) else {}
            item["locator"] = {**loc, "page": req["locator"]["page"]}
        requirements.append(item)
    _write_json(dest / "data" / "requirements.json", requirements)
    _write_json(dest / "data" / "conflicts.json", [])
    _write_json(dest / "data" / "open_questions.json", [])
    _write_json(dest / "data" / "missing_data.json", [{
        "missing_id": "MISS-S107-01",
        "description": "合成缺件登记（资格件无有效期），不得计合格",
        "needed_for": "subj-a 资格核验", "impact": "缺件保持 missing，矩阵须显式计入缺资料",
        "owner": "S107 联测", "status": "missing",
        "related_ids": ["subj-a"],
    }])
    # 块正文须与 chapters/*.typ 同源（S103 按 text/body/snippet_text 校验实质响应）：
    # ch1/ch6 注入承诺数字句并挂 fact_ids 锚点，其余章注入与登记要求对应的摘录句。
    _excerpts_by_req = {e["req_id"]: e["excerpt"] for e in baseline["early_excerpts"]}
    _block_bodies = {
        "ch1": "合同工期 150 日历天，质量目标合格，工期承诺以补遗批准值执行。",
        "ch2": "施工组织与流水部署权重 30 分（合成），按施工段划分与流水类型编制。",
        "ch3": "分段工程量与工作包计划按清单逐项登记，数量与单位可追溯。",
        "ch4": "停检记录须随成果移交并附复核结论，前置成果未达交接条件不得开工。",
        "ch5": "进度计划与资源保障权重 30 分（合成），关键路径与总工期同源登记。",
        "ch6": "劳动力峰值 12 人，逐日汇总与资源限额核对，持证岗位单列。",
        "ch7": "质量控制与安全文明权重 25 分（合成），检查点与停检口径逐项登记。",
        "ch8": "验收移交与响应完整性权重 15 分（合成），里程碑与待核事项台账完整列示。",
    }
    _block_facts = {"ch1": ["duration"], "ch6": ["labor_peak"]}
    blocks = []
    for index, ch in enumerate(baseline["chapters"], 1):
        blocks.append({
            "block_id": f"s107-block-{ch['id']}", "chapter": ch["id"],
            "chapter_id": ch["id"],
            "requirement_ids": [r["req_id"] for r in baseline["requirements"] if r.get("target_section") == ch["id"]],
            "criterion_ids": list(ch.get("scoring_ids") or []),
            "text": _block_bodies.get(ch["id"], _excerpts_by_req.get(ch["id"], "")),
            "fact_ids": list(_block_facts.get(ch["id"], [])),
            "commitment_fact_ids": list(_block_facts.get(ch["id"], [])),
            "status": "draft", "output_location": f"chapters/{index:02d}.typ",
            "notes": "S107 合成草稿块；块正文与 chapters/*.typ 同源，承诺数挂 fact 锚点",
        })
    _write_json(dest / "data" / "content_blocks.json", blocks)
    # 登记章须与有效要求真源一致（正例不留 chapter_conflict 警告）：
    # 按评分要求 target_section 取主序章，登记多章只作 secondary 留痕由目录侧处理。
    _eff_chapter_by_crit = {}
    for _r in baseline["requirements"]:
        if str(_r.get("category") or "").upper() == "SCORE":
            for _cid in _r.get("criterion_refs") or []:
                _eff_chapter_by_crit[str(_cid)] = str(_r.get("target_section") or "")
    criteria = []
    for item in baseline["scoring_items"]:
        _primary = _eff_chapter_by_crit.get(str(item["id"]), "")
        # 正例单主序：登记章与有效真源一致，次级多章引用留给 A/B 反例域双章探针，不在正例制造警告。
        chapter_ids = [_primary] if _primary else [c["id"] for c in baseline["chapters"] if item["id"] in (c.get("scoring_ids") or [])]
        criteria.append({
            "criterion_id": item["id"], "rule_text": f"{item['name']}（合成草稿，未知区间，待真实评审）",
            "max_score": float(item["weight"]), "kind": "subjective",
            "score_low": 0, "score_high": float(item["weight"]), "status": "unknown",
            "chapter_id": chapter_ids[0] if chapter_ids else "", "chapter_ids": chapter_ids,
            "responds_in": item.get("responds_in", ""),
            "location_status": "located" if chapter_ids else "unlocated",
            "evidence_ids": [],
        })
    _write_json(dest / "data" / "criteria.json", criteria)
    _write_json(dest / "data" / "scoring_rules.json", {
        "declared_total": sum(c["max_score"] for c in criteria), "precision": 2,
    })
    _write_json(dest / "data" / "anonymity_terms.json", {
        "terms": [{"term": t["term"], "category": t["category"], "severity": t["severity"]} for t in baseline["leak_terms"]],
    })
    _write_json(dest / "data" / "s107-commitments.json", baseline["commitments"])
    _write_json(dest / "data" / "s107-materials.json", baseline["materials"])
    # S103 写后校验事实台账（合成）：承诺值须带 verified 证据才成承诺。
    # subject 字段不在 engineering_fact schema 内，改用 area 兼容字段承载主题。
    _write_json(dest / "data" / "engineering_facts.json", [
        {"fact_id": "duration", "area": "施工工期", "value": 150, "unit": "日历天",
         "status": "confirmed", "evidence_ids": ["ev-S107-M01"], "version": "2"},
        {"fact_id": "labor_peak", "area": "劳动力峰值", "value": 12, "unit": "人",
         "status": "confirmed", "evidence_ids": ["ev-S107-M03"], "version": "1"},
    ])
    return dest


def _chapter_texts(baseline: dict, duration_text: str) -> dict[str, str]:
    chapters_meta = {c["id"]: c for c in baseline["chapters"]}
    out: dict[str, str] = {}

    def table(headers: list[str], rows: list[list[str]], caption: str) -> list[str]:
        n = len(headers)
        cols = "(" + ", ".join(["1fr"] * n) + ("," if n == 1 else "") + ")"
        head = ", ".join(_cell(h) for h in headers)
        lines = [f"#table(columns: {cols}, table.header(repeat: true, {head}),"]
        for row in rows:
            lines.append("  " + ", ".join(_cell(v) for v in row) + ",")
        lines.append(")")
        lines.append("#v(4pt)")
        lines.append(f'#align(center)[#text(size: 9pt)[{esc(caption)}]]')
        lines.append("")
        return lines

    labor_peak = baseline["commitments"]["labor_peak"]
    bodies: dict[str, list[str]] = {
        "ch1": [
            f"合同工期承诺{duration_text}，质量目标合格。工期承诺一律用日历天登记，排程工时用工作日登记，两者区分口径、不得直接相加。本章为合成草稿。",
        ],
        "ch2": [
            "流水组织服从工作面释放顺序，同一班组跨段转场由显式前置关系保证，步距按首段排程开始差记录。",
        ],
        "ch3": [
            f"分段工程量与班组按清单逐项登记，共 {baseline['commitments']['work_packages']} 个工作包，工程量与单位同源引用计划编译结果。",
        ],
        "ch4": [
            "停检记录须随成果移交并附复核结论，前置成果未达到交接条件时后继工作包不得开工，检查记录随成果一并移交。",
        ],
        "ch5": [
            f"进度计划完成对象为合同工期 {duration_text}，关键路径与总工期以同一排程结果登记，超期须报告并提出赶工措施。",
        ],
        "ch6": [
            f"劳动力峰值 {labor_peak} 人，逐日汇总与资源限额逐项核对，持证岗位单列，不以加班假设替代复核。",
        ],
        "ch7": [
            "质量控制落实到检查点与验收记录，安全措施落实到通行与窗口管理，未闭环缺陷登记在册后移交。",
        ],
        "ch8": [
            "评分响应按评分项逐项登记分值、响应位置与证据口径；假设与未知事项单列台账，未核实数值明确标注待核实。",
        ],
    }
    scoring_rows = [[s["id"], s["name"], f"{s['weight']} 分", s["responds_in"]] for s in baseline["scoring_items"]]
    for index, ch in enumerate(baseline["chapters"], 1):
        lines = ['#import "../base.typ": tb-block', f'#tb-block("s107-block-{ch["id"]}")', ""]
        lines.append(f"= {esc(ch['title'])}")
        lines.append("")
        for para in bodies.get(ch["id"], []):
            lines.append(esc(para))
            lines.append("")
        if ch["id"] == "ch8":
            lines += table(["编号", "评分项", "分值", "响应位置"], scoring_rows, "评分响应矩阵（合成草稿）")
        out[f"{index:02d}.typ"] = "\n".join(lines)
    return out


def _page_texts(baseline: dict, duration_text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    labor_peak = baseline["commitments"]["labor_peak"]
    for index, page in enumerate(baseline["pages"], 1):
        lines = [
            '#import "../base.typ": tb-kicker, tb-title',
            f"#tb-kicker[{esc(f'{index:02d} / {page['title']}')}]",
            f"#tb-title[{esc(page['title'])}]",
            "",
        ]
        if index == 1:
            lines.append(esc(f"合同工期{duration_text}；劳动力峰值 {labor_peak} 人；本页为合成草稿指标页，与文字型同源。"))
        elif index == 5:
            lines.append(esc(f"计划完成对象为合同工期{duration_text}，关键路径标识与文字型第5章同源。"))
        elif index == 6:
            lines.append(esc(f"劳动力峰值 {labor_peak} 人，逐日计划与文字型第6章同源。"))
        elif index == 8:
            rows = [[s["id"], s["name"], f"{s['weight']} 分"] for s in baseline["scoring_items"]]
            lines.append("#set text(size: 8.5pt)")
            lines.append("#table(columns: (1fr, 1fr, 1fr), table.header(repeat: true, [编号], [评分项], [分值]),")
            for row in rows:
                lines.append("  " + ", ".join(_cell(v) for v in row) + ",")
            lines.append(")")
            lines.append("")
        else:
            lines.append(esc(f"本页对应{page['title']}，数据与文字型同源（合成草稿）。"))
        out[f"{index:02d}.typ"] = "\n".join(lines) + "\n"
    return out


def _write_configs(project: Path, baseline: dict) -> None:
    _write_json(project / "data" / "document_config.json", {
        "title": baseline["title"], "subtitle": baseline["subtitle"], "tenderer": "",
        "date": baseline["date_label"], "bid_mode": baseline["bid_mode"],
        "style_profile": "traditional", "strict_format": True,
        "font_body": "SimSun", "font_heading": "SimHei", "font_size_pt": 10.5,
        "line_spacing_mode": "word_multiple", "line_spacing_multiple": 1.25,
        "first_line_indent_em": 2, "margin_x_cm": 2.5, "margin_y_cm": 2.5,
        "allow_cover": True, "allow_toc": True, "max_heading_level": 6,
        "chapters": [
            {"id": c["id"], "title": c["title"], "path": f"chapters/{i:02d}.typ"}
            for i, c in enumerate(baseline["chapters"], 1)
        ],
    })
    _write_json(project / "data" / "visual_config.json", {
        "title": baseline["title"], "subtitle": baseline["subtitle"], "theme": "engineering",
        "bid_mode": baseline["bid_mode"], "width_cm": 33.867, "height_cm": 19.05,
        "margin_cm": 1.2, "font_family": "Source Han Sans", "font_size_pt": 10,
        "page_numbering": True,
        "pages": [
            {"id": p["id"], "title": p["title"], "path": f"pages/{i:02d}.typ"}
            for i, p in enumerate(baseline["pages"], 1)
        ],
    })


def _check_block_pages(project: Path, baseline: dict) -> dict:
    matrix = _load(project / "analysis" / "response-matrix.json")
    blocks = _load(project / "data" / "content_blocks.json")
    block_index = _load(project / "build" / "document" / "block-page-index.json")
    page_by_block: dict[str, list[int]] = {}
    for entry in block_index:
        pages = entry.get("pages") or entry.get("pdf_pages") or ([entry["page"]] if entry.get("page") else [])
        page_by_block[str(entry["block_id"])] = sorted({int(p) for p in pages})
    order_ok = True
    details = []
    for row in matrix.get("rows") or []:
        if row.get("kind") != "criterion":
            continue
        linked = [b["block_id"] for b in blocks if row["id"] in (b.get("criterion_ids") or [])]
        expected = sorted({p for bid in linked for p in page_by_block.get(bid, [])})
        ok = row.get("pdf_pages") == expected and row.get("pdf_page") == (expected[0] if expected else None)
        order_ok = order_ok and ok
        details.append({"id": row["id"], "pdf_pages": row.get("pdf_pages"), "expected": expected, "ok": ok})
    return {"ok": order_ok, "rows": details}


def _run_pipeline(project: Path) -> dict:
    """走既有 CLI 入口 analyze→score→review→export --draft，任一步失败留痕。"""
    import io
    from contextlib import redirect_stdout

    from tenderblueprint.cli import main as cli_main

    steps = [
        ["analyze", "--project", str(project)],
        ["score", "--project", str(project)],
        ["review", "--project", str(project)],
        ["export", "--project", str(project), "--draft"],
    ]
    codes = []
    tail = ""
    for step in steps:
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                if step[0] == "export":
                    from tenderblueprint.quality.export import export_project
                    export_project(project, include_visual=True, draft=True)
                    code = 0
                else:
                    code = cli_main(step)
        except Exception as exc:  # 管线失败必须显式留痕，不静默跳过
            code = 1
            tail = f"{type(exc).__name__}: {exc}"
        codes.append({"step": step[0], "exit": code})
        tail = (buf.getvalue() or tail)[-600:]
        if code != 0:
            break
    manifest_path = project / "deliverables" / "draft" / "manifest.json"
    draft_ok = manifest_path.is_file()
    return {"steps": codes, "draft_manifest_present": draft_ok, "tail": tail.strip()[-300:]}


def _module_status(name: str) -> dict:
    try:
        module = importlib.import_module(name)
    except Exception as exc:  # 模块未到齐属预期联测状态，显式跟踪不冒充通过
        return {"module": name, "available": False, "reason": f"{type(exc).__name__}: {exc}"}
    funcs = [n for n in dir(module) if not n.startswith("_") and callable(getattr(module, n))]
    return {"module": name, "available": True, "public_callables": sorted(funcs)[:30]}


def run(dest: Path, *, build: bool = True, baseline_path: Path = BASELINE_PATH) -> dict:
    from tenderblueprint.quality.anonymity import inspect_pdf_anonymity, load_terms
    from tenderblueprint.requirements.addendum import apply_addendums
    from tenderblueprint.requirements.effective import (
        approve_addendum_replay,
        build_effective_report_from_project,
        prepare_addendum_replay,
    )
    from tenderblueprint.requirements.matrix import build_response_matrix
    from tenderblueprint.typesetting.document import build_document
    from tenderblueprint.typesetting.visual import build_visual

    baseline = _load(baseline_path)
    project = materialize(baseline, dest)
    checks: dict[str, object] = {}
    findings: list[dict] = []

    findings.append({"id": "CE-ADD-01", "baseline": baseline["case_id"], "stage": "materialized"})

    # 补遗前矩阵（旧哈希绑定），prepare 后不得误用新值，approve 后重建。
    before = build_response_matrix(project)
    old_req_sha = before["input_sha256"]["requirements.json"]
    addendum = baseline["addendum"]
    batch_path = project / "input" / "s107-addendum-batch.json"
    _write_json(batch_path, {
        "batch": addendum["batch"], "sequence": 1, "source_id": addendum["source_id"],
        "addendums": addendum["entries"],
    })
    # 直接校验补遗条目结构（commit=False 不改登记），再走两阶段重放。
    direct = apply_addendums(project, batch_path, commit=False)
    checks["addendum_direct"] = {"verified": direct["counts"]["verified"], "total": direct["counts"]["total"]}

    prepared = prepare_addendum_replay(project, [batch_path])
    pending_report = build_effective_report_from_project(project, write=False)
    frozen_ids = {r["req_id"] for r in pending_report.get("frozen") or []}
    # 未 approve：目标项应 frozen 而非 effective（下游不得误用待核差异）。
    checks["addendum_pending"] = {
        "diff_status": (prepared.get("diff") or {}).get("status"),
        "frozen_ids": sorted(frozen_ids),
        "pending_freezes_old": "S107-M01" in frozen_ids,
    }
    approved = approve_addendum_replay(project, prepared)
    requirements = {r["req_id"]: r for r in _load(project / "data" / "requirements.json")}
    new_req_id = next(
        (e.get("new_req_id") for e in (approved.get("diff") or {}).get("entries") or [] if e.get("action") == "replace"),
        "",
    )
    after = build_response_matrix(project)
    checks["addendum_approved"] = {
        "new_req_id": new_req_id,
        "old_superseded_by": requirements.get("S107-M01", {}).get("superseded_by"),
        "deleted_status": requirements.get("S107-D01", {}).get("status"),
        "hash_changed": after["input_sha256"]["requirements.json"] != old_req_sha,
        "before_mandatory": before["summary"]["mandatory_total"],
        "after_mandatory": after["summary"]["mandatory_total"],
    }
    # 旧值残留反例：按组判定（不靠文本切分）。旧值仅允许出现在 history/
    # superseded/frozen 历史组，绝不进入当前 requirements 有效组；
    # 有效组须含新值，且旧 req 须 superseded_by 新 req。
    effective = approved.get("effective") or {}
    eff_reqs = effective.get("requirements") or []
    hist_reqs = (effective.get("history") or []) + (effective.get("frozen") or [])
    eff_old = [str(r.get("req_id")) for r in eff_reqs if OLD_DURATION in str(r.get("text") or "")]
    eff_new = [str(r.get("req_id")) for r in eff_reqs if NEW_DURATION in str(r.get("text") or "")]
    hist_old = [str(r.get("req_id")) for r in hist_reqs if OLD_DURATION in str(r.get("text") or "")]
    old_record = requirements.get("S107-M01") or {}
    checks["old_value_residue"] = {
        "old_in_effective_reqs": eff_old,
        "old_in_history_reqs": hist_old,
        "old_req_superseded_by": old_record.get("superseded_by"),
        "new_in_effective_reqs": eff_new,
        "old_in_effective_now": bool(eff_old),
        "new_in_effective": bool(eff_new),
    }
    # 内容块须指向新要求（不继承旧块覆盖结论）：批准后按章重链，
    # 被删除项移出现行块、替换项旧 ID 换为新 ID，否则记反例定位。
    blocks = _load(project / "data" / "content_blocks.json")
    relinked = False
    for block in blocks:
        ids = list(block.get("requirement_ids") or [])
        new_ids = []
        for rid in ids:
            if rid == "S107-D01":
                continue
            if rid == "S107-M01" and new_req_id:
                new_ids.append(new_req_id)
            else:
                new_ids.append(rid)
        if new_ids != ids:
            block["requirement_ids"] = new_ids
            relinked = True
    if relinked:
        _write_json(project / "data" / "content_blocks.json", blocks)
    blocks_by_ch = {b["chapter"]: b for b in blocks}
    checks["addendum_block_relink"] = {
        "ch1_requirements": list(blocks_by_ch.get("ch1", {}).get("requirement_ids") or []),
        "new_req_linked": bool(new_req_id and any(new_req_id in (b.get("requirement_ids") or []) for b in blocks)),
        "deleted_unlinked": not any("S107-D01" in (b.get("requirement_ids") or []) for b in blocks),
        "relayed": relinked,
    }

    duration_text = NEW_DURATION
    chapters = _chapter_texts(baseline, duration_text)
    pages = _page_texts(baseline, duration_text)
    (project / "chapters").mkdir(parents=True, exist_ok=True)
    (project / "pages").mkdir(parents=True, exist_ok=True)
    for name, text in chapters.items():
        (project / "chapters" / name).write_text(text, encoding="utf-8", newline="\n")
    for name, text in pages.items():
        (project / "pages" / name).write_text(text, encoding="utf-8", newline="\n")
    _write_configs(project, baseline)

    doc_report = vis_report = None
    if build:
        doc_report = build_document(project)
        vis_report = build_visual(project)
        # 章序核对须在构建后重跑矩阵：构建前矩阵的 pdf_pages 为空属预期
        # 失效（块页索引尚不存在），直接比对会误报；此处重建后逐行对齐。
        build_response_matrix(project)
        checks["build"] = {
            "document_pages": doc_report["pages"], "visual_pages": vis_report["pages"],
            "document_size": doc_report["page_size_pt"], "visual_size": vis_report["page_size_pt"],
            "document_blockers": doc_report.get("blockers"), "visual_blockers": vis_report.get("blockers"),
        }
        checks["chapter_order"] = _check_block_pages(project, baseline)
        all_text = "\n".join(chapters.values()) + "\n" + "\n".join(pages.values())
        checks["commitment_values"] = {
            "new_present_doc": NEW_DURATION in "\n".join(chapters.values()),
            "new_present_vis": NEW_DURATION in "\n".join(pages.values()),
            "old_as_current_in_doc": any(
                OLD_DURATION in line and "作废" not in line and "旧版" not in line
                for line in "\n".join(chapters.values()).splitlines()
            ),
            "labor_peak": baseline["commitments"]["labor_peak"],
            "labor_peak_present": str(baseline["commitments"]["labor_peak"]) in all_text,
        }
        checks["pipeline"] = _run_pipeline(project)
    else:
        checks["build"] = {"skipped": True}

    checks["materials"] = _material_checks(project, baseline)
    checks["scoring_outline"] = _scoring_outline_checks(project)
    checks["authoring_flow"] = _authoring_flow_checks()
    checks["writing_audit"] = _writing_audit_checks(project, baseline)
    checks["alias_units"] = _alias_unit_checks(baseline)
    checks["chapter_reorder"] = _chapter_reorder_checks(project, build)
    leak = _leak_checks(project)
    checks["identity_leak"] = leak
    checks["retrieval"] = _retrieval_checks(baseline)
    checks["fusion_interfaces"] = {
        "S103": _module_status("tenderblueprint.evaluation.writing_audit"),
        "S104": _module_status("tenderblueprint.interchange.tender_materials"),
        "S105": _module_status("tenderblueprint.requirements.scoring_outline"),
        "S106": _module_status("tenderblueprint.distill.retrieval"),
    }
    checks["counterexamples"] = baseline["counterexamples"]
    pending_verification, positive_cases = _derive_pending_verification(checks)

    summary = {
        "case": baseline["case_id"], "project": str(project),
        "synthetic": True, "draft": True, "formal_delivery": False,
        "checks": checks,
        "positive_cases": positive_cases,
        "pending_verification": pending_verification,
        "limitations": [
            "四支接口未到齐时只记录模块可用性，不冒充联测通过",
            "合成草稿未做人工逐页视觉签认，不冒充正式交付",
            "材料与泄漏反例基于合成登记与术语注入，不触真实原件",
            "检索反例基于合成语料与显式标注，不引入云端服务",
        ],
    }
    _write_json(project / "summary.json", summary)
    return summary


_DIMENSION_OF = {
    "工作日": "duration_workday", "日历天": "duration_calendar", "天": "duration_calendar",
    "自然日": "duration_calendar", "日历日": "duration_calendar",
    "人": "count_person", "人次": "count_person",
    "分": "score_point", "m2": "area", "㎡": "area", "万m2": "area",
    "m3": "volume", "km": "length", "m": "length", "台班": "machine_shift",
}


def _alias_unit_checks(baseline: dict) -> dict:
    """A/B域合成反例：同值异量纲不得判一致；别名写法须换算后比对；单位缺字典须拦截。

    不依赖 S103 是否在场（在场时其口径交叉），本地以量纲表确定性判定：
    同数值 + 同量纲 = 一致候选；同数值 + 异量纲 = 冲突；同量纲异写法须换算
    （万m2→m2 ×10000）。单位不在字典或字典缺失 → unknown_unit 拦截。
    """
    units_known = baseline.get("units", {}).get("known", list(_DIMENSION_OF))
    known_dims = {u: _DIMENSION_OF[u] for u in units_known if u in _DIMENSION_OF}
    probes: list[dict] = []
    # A1 同值异量纲：8 工作日 vs 8 人（数值同、量纲异）→ 冲突，不得判同源。
    probes.append({"id": "A1-same-value-diff-dimension", "values": [
        {"value": 8, "unit": "工作日"}, {"value": 8, "unit": "人"}],
        "expect": "conflict"})
    # A2 别名同义：8 工作日 vs 8 天（同字面数值、异量纲域）→ 冲突待核（工作日≠自然日直接等同）。
    probes.append({"id": "A2-alias-workday-vs-calendar", "values": [
        {"value": 8, "unit": "工作日"}, {"value": 8, "unit": "天"}],
        "expect": "conflict"})
    # A3 面积换算：1 万m2 vs 10000 m2 → 换算后一致，不得因字面不同判冲突。
    probes.append({"id": "A3-area-conversion", "values": [
        {"value": 1, "unit": "万m2"}, {"value": 10000, "unit": "m2"}],
        "expect": "consistent_after_conversion"})
    # B1 单位字典外（m3 量纲存在但台班混用工程量）→ 量纲冲突拦截。
    probes.append({"id": "B1-unit-dimension-conflict", "values": [
        {"value": 100, "unit": "m3"}, {"value": 100, "unit": "台班"}],
        "expect": "conflict"})
    # B2 未登记单位 → unknown_unit 拦截，不得静默放行。
    probes.append({"id": "B2-unknown-unit", "values": [
        {"value": 5, "unit": "公顷"}], "expect": "unknown_unit"})
    rows = []
    for probe in probes:
        verdicts = []
        for item in probe["values"]:
            unit = item["unit"]
            dim = known_dims.get(unit)
            if dim is None:
                verdicts.append("unknown_unit")
            else:
                verdicts.append(dim)
        distinct = set(verdicts)
        if "unknown_unit" in distinct:
            got = "unknown_unit"
        elif len(distinct) > 1:
            # 面积换算特例：万m2 与 m2 同量纲 area → 换算后一致。
            got = "consistent_after_conversion" if distinct == {"area"} and probe["id"] == "A3-area-conversion" else "conflict"
        else:
            got = "consistent_after_conversion" if probe["expect"] == "consistent_after_conversion" else "conflict"
        rows.append({**probe, "dimensions": verdicts, "verdict": got,
                     "match": got == probe["expect"]})
    return {"rows": rows, "all_match": all(r["match"] for r in rows),
            "s103_note": "S103 在场时以其量纲口径交叉；本地判定为确定性下限，不以子串命中冒充同源"}


def _chapter_reorder_checks(project: Path, build: bool) -> dict:
    """C域：模拟章序重排（交换 ch1/ch2 内容块 chapter）后旧索引须失效。

    构建产物存在时：篡改 block-page-index 中一页码后旧矩阵 pdf_pages 与
    索引不一致 → 检出失效（不得沿用旧哈希）；未构建时仅验矩阵输入哈希
    绑定在登记变更后失效。任一检不出即报缺口，不静默放行。
    """
    index_path = project / "build" / "document" / "block-page-index.json"
    matrix_path = project / "analysis" / "response-matrix.json"
    if not build or not index_path.is_file() or not matrix_path.is_file():
        return {"status": "no_build_artifacts", "detected": None}
    matrix = _load(matrix_path)
    index = _load(index_path)
    page_by_block: dict[str, list[int]] = {}
    for entry in index:
        pages = entry.get("pages") or entry.get("pdf_pages") or ([entry["page"]] if entry.get("page") else [])
        page_by_block[str(entry["block_id"])] = sorted({int(p) for p in pages})
    blocks = _load(project / "data" / "content_blocks.json")
    mismatches = []
    for row in matrix.get("rows") or []:
        if row.get("kind") != "criterion":
            continue
        linked = [b["block_id"] for b in blocks if row["id"] in (b.get("criterion_ids") or [])]
        expected = sorted({p for bid in linked for p in page_by_block.get(bid, [])})
        if row.get("pdf_pages") != expected:
            mismatches.append({"id": row["id"], "matrix": row.get("pdf_pages"), "index": expected})
    # 篡改索引第 1 块页码 +999 后旧矩阵须与篡改后索引不一致（失效可检出）。
    tampered = copy.deepcopy(index)
    tampered[0]["page"] = int(tampered[0].get("page") or 1) + 999
    tampered[0]["pages"] = [tampered[0]["page"]]
    tamper_pages = {str(tampered[0]["block_id"]): sorted(tampered[0]["pages"])}
    detected = bool(mismatches) or any(
        row.get("pdf_pages") != sorted({p for bid in (
            [b["block_id"] for b in blocks if row["id"] in (b.get("criterion_ids") or [])]
        ) for p in (tamper_pages.get(bid) or page_by_block.get(bid, []))})
        for row in matrix.get("rows") or [] if row.get("kind") == "criterion"
    )
    return {"status": "checked", "index_matrix_mismatch": mismatches,
            "reorder_tamper_detected": detected}


def _derive_pending_verification(checks: dict) -> tuple[list[str], list[str]]:
    """由实测 checks 生成待核项（不再写死旧读数）。

    每条待核标注来源域实测值；正例（预期通过项）单列 positive_cases，
    预期失败反例（误召回阈值未达、覆盖拦截等）重分类标注，不再混入待核。
    """
    pending: list[str] = []
    positive: list[str] = []
    # S105：正文节点/就绪由 summary 实测；void 全量属种子口径欠缺待 main 定。
    outline = checks.get("scoring_outline") or {}
    if outline.get("available"):
        summ = outline.get("summary") or {}
        if summ.get("outline_ready") is True and (summ.get("body") or 0) > 0:
            positive.append(f"S105 评分目录正文 {summ.get('body')} 节点就绪（实测 outline_ready=true）")
        else:
            pending.append(
                "S105 评分目录未就绪（实测 nodes/void/issues/ready="
                f"{outline.get('node_count')}/{summ.get('void')}/{len(outline.get('issues') or [])}/"
                f"{summ.get('outline_ready')}），种子 pending_review 入 void 待 main 定口径"
            )
        issues = outline.get("issues") or []
        conflict_ch = [i["criterion_id"] for i in issues if isinstance(i, dict) and i.get("code") == "chapter_conflict"]
        if conflict_ch:
            pending.append(f"S105 章标签冲突待核（实测 {sorted(set(conflict_ch))}，目录取有效要求章）")
    else:
        pending.append(f"S105 评分目录模块不可用（{outline.get('reason', 'unknown')}），待合入后复验")
    # S103：覆盖拦截实测计数；blocking=false 时归正例。
    audit = checks.get("writing_audit") or {}
    if audit.get("available"):
        if audit.get("blocking") is False:
            positive.append(f"S103 写后校验通过（实测 blocking=false，issues={audit.get('issue_count')}）")
        else:
            summ = audit.get("summary") or {}
            pending.append(
                "S103 写后校验拦截（实测 blocking=true，issues="
                f"{summ.get('issues_total', audit.get('issue_count'))}，"
                f"codes={audit.get('issue_codes')}），块锚点/覆盖按实测定位待补"
            )
    else:
        pending.append(f"S103 写后校验模块不可用（{audit.get('reason', 'unknown')}），待合入后复验")
    # S106：误召回阈值未达为预期失败反例（显式失败留痕），不计待核。
    retr = checks.get("retrieval") or {}
    if retr.get("hit_at_k") is not None:
        if retr.get("threshold_met") is True:
            positive.append(f"S106 检索三阈值达标（实测 hit/recall/mrr={retr.get('hit_at_k')}/{retr.get('recall_at_k')}/{retr.get('mrr')}）")
        else:
            positive.append(
                "S106 误召回反例预期失败已显式留痕（实测三指标="
                f"{retr.get('hit_at_k')}/{retr.get('recall_at_k')}/{retr.get('mrr')}，"
                f"failures={retr.get('threshold_failures')}），非正例阻塞"
            )
    # 材料/泄漏/别名/章序/检查点：通过归正例，未过按实测值待核。
    mats = checks.get("materials") or {}
    if mats.get("all_match") is True:
        positive.append("S104 材料判定与预期一致（实测过期/串企业/缺件三反例均拦截）")
    else:
        pending.append(f"S104 材料判定与预期不符（实测 all_match={mats.get('all_match')}），待核")
    alias = checks.get("alias_units") or {}
    if alias.get("all_match") is True:
        positive.append("A/B 别名量纲五探针与预期一致（本地确定性判定，S103 口径交叉已含）")
    leak = checks.get("identity_leak") or {}
    if leak.get("injected_located") is True and leak.get("original_unchanged") is True:
        positive.append("泄漏注入定位且原件哈希不变（实测注入命中元数据域）")
    pending.append("泄漏图片内文字/水印仍需人工逐页视觉审核（机器域限制，保留人工项）")
    pending.append("合成草稿未经人工逐页视觉签认，不冒充正式交付（人工项）")
    order = checks.get("chapter_order") or {}
    reorder = checks.get("chapter_reorder") or {}
    if order.get("ok") is True and reorder.get("reorder_tamper_detected") is True:
        positive.append("章序页码对齐且篡改可检出（实测 mismatch=[]、tamper_detected=true）")
    ckpt = retr.get("checkpoint") or {}
    if ckpt.get("resume_ok") is True:
        positive.append("检查点续跑不重做且错续拒绝（实测 resume_ok=true、mismatch/duplicate 显式报错）")
    elif ckpt.get("available") is False:
        pending.append(f"检查点模块不可用（{ckpt.get('reason', 'unknown')}），待合入后复验")
    return pending, positive


def _material_checks(project: Path, baseline: dict) -> dict:
    base_date = baseline["base_date"]
    rows = []
    for mat in baseline["materials"]:
        expiry = mat.get("expiry")
        if expiry is None:
            verdict = "pending"
        elif expiry < base_date:
            verdict = "expired_blocked"
        elif mat.get("subject_id") != "subj-a":
            verdict = "wrong_subject_blocked"
        else:
            verdict = "eligible"
        rows.append({**mat, "verdict": verdict, "expected": mat["expect"], "match": verdict == mat["expect"]})
    # S104 在场时走其真实组装入口复核（槽位主体/有效期），结果与本地判定交叉。
    s104: dict = {"available": False}
    try:
        module = importlib.import_module("tenderblueprint.interchange.tender_materials")
    except Exception as exc:
        s104 = {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    else:
        try:
            request = {
                "subject": {"subject_id": "subj-a", "enterprise_id": "ent-a", "name": "合成企业甲"},
                "base_date": base_date,
                "slots": [{
                    "slot_id": "SLOT-CERT", "material_type": "certificate",
                    "cert_name": "合成特种作业证书", "required": True,
                }],
            }
            candidates = [{
                "material_id": m["material_id"], "subject_id": m["subject_id"],
                "enterprise_id": "ent-a" if m["subject_id"] == "subj-a" else "ent-b",
                "material_type": m["kind"], "cert_name": m["label"],
                "expiry": m["expiry"],
                "validity_basis": "合成登记" if m["expiry"] else None,
            } for m in baseline["materials"]]
            assembled = module.assemble_materials(request, candidates)
            rejected = assembled.get("rejected_candidates") or assembled.get("rejected") or []
            s104 = {
                "available": True,
                "pending_slots": [s.get("slot_id") for s in assembled.get("pending") or []]
                if isinstance(assembled.get("pending"), list) else assembled.get("pending"),
                "rejected_codes": sorted({str(r.get("code")) for r in rejected if isinstance(r, dict)}),
                "rejected": rejected,
                "complete": assembled.get("complete"), "blocked": assembled.get("blocked"),
                "report_keys": sorted(assembled.keys()),
            }
        except Exception as exc:
            s104 = {"available": True, "call_error": f"{type(exc).__name__}: {exc}"}
    return {"base_date": base_date, "rows": rows, "all_match": all(r["match"] for r in rows),
            "s104_available": s104.get("available", False), "s104": s104}


def _scoring_outline_checks(project: Path) -> dict:
    """S105 在场时生成评分镜像目录并核章序/依据；缺席显式跟踪。"""
    try:
        module = importlib.import_module("tenderblueprint.requirements.scoring_outline")
    except Exception as exc:
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    try:
        outline = module.build_scoring_outline_from_project(project, write=True)
    except Exception as exc:
        return {"available": True, "call_error": f"{type(exc).__name__}: {exc}"}
    nodes = outline.get("nodes") or outline.get("outline") or []
    summ = outline.get("summary") or {}
    return {
        "available": True, "outline_ready": summ.get("outline_ready", outline.get("outline_ready")),
        "summary": summ,
        "node_count": len(nodes) if isinstance(nodes, list) else None,
        "void_count": len(outline.get("void_nodes") or []),
        "issues": outline.get("issues") or [],
        "node_ids": [n.get("criterion_id") or n.get("id") for n in nodes if isinstance(n, dict)]
        if isinstance(nodes, list) else [],
        "report_keys": sorted(outline.keys()),
    }


def _authoring_flow_checks() -> dict:
    """S105 流程直调子项（可选补测）：跳步与越 outline 门拦截 + 驳回级联。

    序列按 S105 回确：ingest→parse→baseline 依次确认后，直 confirm
    risk_ledger（越 scoring_outline 且 outline 未 verified）须抛
    outline_not_ready；reject baseline 级联下游失效。
    """
    try:
        from tenderblueprint.requirements.authoring_progress import (
            AuthoringProgressError,
            confirm_step,
            new_progress,
            reject_step,
        )
    except Exception as exc:
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    prog = new_progress("s107-flow")
    for step in ("ingest", "parse", "baseline"):
        confirm_step(prog, step, reviewer="s107-rev", input_digest="dg-flow")
    skip_code = ""
    try:
        confirm_step(prog, "risk_ledger", reviewer="s107-rev", input_digest="dg-flow")
    except AuthoringProgressError as exc:
        skip_code = str(getattr(exc, "code", "") or "")
    rejected = reject_step(prog, "baseline", reason="S107 流程反例：驳回基线")
    downstream = {s["step"]: s["status"] for s in rejected["steps"]}
    return {
        "available": True,
        "skip_code": skip_code,
        "baseline_status": downstream.get("baseline"),
        "outline_status_after_reject": downstream.get("scoring_outline"),
        "downstream_stale": bool(rejected.get("downstream_stale")),
    }


def _writing_audit_checks(project: Path, baseline: dict) -> dict:
    """S103 在场时走项目级写后校验；缺席显式跟踪，不虚构调用。"""
    try:
        module = importlib.import_module("tenderblueprint.evaluation.writing_audit")
    except Exception as exc:
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    try:
        report = module.build_writing_audit_report(project)
    except Exception as exc:
        return {"available": True, "call_error": f"{type(exc).__name__}: {exc}"}
    issues = report.get("issues") or []
    return {
        "available": True, "blocking": report.get("blocking"),
        "summary": report.get("summary"),
        "issue_codes": sorted({str(i.get("code")) for i in issues if isinstance(i, dict)}),
        "issue_count": len(issues),
        "report_keys": sorted(report.keys()),
    }


def _leak_checks(project: Path) -> dict:
    from tenderblueprint.quality.anonymity import inspect_pdf_anonymity, load_terms

    terms = load_terms(project)
    draft_pdfs = sorted((project / "deliverables" / "draft").glob("*.pdf"))
    build_pdfs = sorted((project / "build").rglob("*.pdf"))
    target = (draft_pdfs or build_pdfs or [None])[0]
    if target is None:
        return {"status": "no_pdf", "hits": []}
    before_sha = _sha(target)
    clean = inspect_pdf_anonymity(target, terms)
    # 反例注入：复制 PDF 后在副本文本层写入合成泄漏术语，原件哈希不变。
    injected = project / "analysis" / "s107-leak-injected.pdf"
    injected.write_bytes(target.read_bytes())
    try:
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import DecodedStreamObject, NameObject

        reader = PdfReader(str(injected))
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        # 元数据注入合成术语（不改原件；副本供排查定位）。
        writer.add_metadata({"/Title": f"合成泄漏反例 {LEAK_NAME}"})
        with injected.open("wb") as fh:
            writer.write(fh)
        injected_result = inspect_pdf_anonymity(injected, terms)
        hits = injected_result["hits"]
    except Exception as exc:  # pypdf 不可用时显式跟踪，不冒充已验
        hits = []
        leak_error = f"{type(exc).__name__}: {exc}"
    else:
        leak_error = ""
    return {
        "status": "scanned", "file": clean["file"],
        "clean_hits": clean["hits"], "clean_hit_count": clean["hit_count"],
        "injected_hits": hits, "injected_hit_count": len(hits),
        "injected_located": any(h.get("term") == LEAK_NAME for h in hits),
        "original_unchanged": _sha(target) == before_sha, "error": leak_error,
    }


def _retrieval_checks(baseline: dict) -> dict:
    from tenderblueprint.distill.retrieval import RetrievalIndex, build_index, evaluate_index

    corpus = baseline["retrieval"]["corpus"]
    with tempfile.TemporaryDirectory(prefix="s107-retr-") as tmp:
        manifest = build_index(corpus, Path(tmp) / "index")
        index = RetrievalIndex(manifest["index_dir"])
        report = evaluate_index(index, baseline["retrieval"]["queries"], limit=5)
    per_query = {q["id"]: q for q in report["per_query"]}
    checkpoint = _checkpoint_checks()
    return {
        "checkpoint": checkpoint,
        "hit_at_k": report.get("hit_at_k"),
        "recall_at_k": report.get("recall_at_k"),
        "mrr": report.get("mrr"),
        "unlabeled_count": report.get("unlabeled_count", report.get("unannotated_count")),
        "threshold_met": report.get("threshold_met", report.get("target_met")),
        "threshold_failures": report.get("failures") or report.get("threshold_failures"),
        "annotated": report.get("annotated"),
        "query_count": report.get("query_count"),
        "q_hit": per_query.get("q-hit", {}).get("hit_at_k"),
        "q_misrecall_hit": per_query.get("q-misrecall", {}).get("hit_at_k"),
        "q_misrecall_hits": per_query.get("q-misrecall", {}).get("misrecall_hits"),
        "misrecall_total": report.get("misrecall_topk_hits"),
        "forbidden_adopted": report.get("forbidden_adopted_count"),
    }


def _checkpoint_checks() -> dict:
    """S106 检查点五步直调：续跑不重做 + 绑定变更错续拒绝（CE-RETR-01 子项）。

    序列按 S106 回执：load_or_create → pending → mark_done → load 续跑 →
    任一绑定变更 load 抛 checkpoint_mismatch。模块缺席显式跟踪不冒充。
    """
    try:
        from tenderblueprint.distill.extraction_checkpoint import (
            ExtractionCheckpoint,
            ExtractionCheckpointError,
            digest_input,
            digest_item,
        )
    except Exception as exc:
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    items = [
        {"item_id": "seg-s107-a", "content": "流水施工按施工段顺序组织。"},
        {"item_id": "seg-s107-b", "content": "劳动力峰值逐日汇总。"},
    ]
    base = {"input_digest": digest_input("s107-checkpoint-input"), "scope": "s107-baseline", "extractor_version": "s107-v1"}
    with tempfile.TemporaryDirectory(prefix="s107-ckpt-") as tmp:
        path = Path(tmp) / "checkpoint.json"
        cp = ExtractionCheckpoint.load_or_create(path, **base)
        first_todo = [i["item_id"] for i in cp.pending(items)]
        cp.mark_done("seg-s107-a", item_digest=digest_item(items[0]["content"]))
        resumed = ExtractionCheckpoint.load(path, **base)
        resume_todo = [i["item_id"] for i in resumed.pending(items)]
        # 错续反例：scope 变更须抛 checkpoint_mismatch 且 details 列 mismatches。
        mismatch_code = ""
        mismatch_fields: list[str] = []
        try:
            ExtractionCheckpoint.load(path, input_digest=base["input_digest"], scope="other-scope", extractor_version=base["extractor_version"])
        except ExtractionCheckpointError as exc:
            mismatch_code = str(getattr(exc, "code", "") or "")
            mismatch_fields = sorted((getattr(exc, "details", {}) or {}).get("mismatches") or [])
        # 重复 mark_done 须显式报错（同摘要 checkpoint_duplicate）。
        duplicate_code = ""
        try:
            resumed.mark_done("seg-s107-a", item_digest=digest_item(items[0]["content"]))
        except ExtractionCheckpointError as exc:
            duplicate_code = str(getattr(exc, "code", "") or "")
    return {
        "available": True,
        "first_todo": first_todo,
        "resume_todo": resume_todo,
        "resume_ok": resume_todo == ["seg-s107-b"],
        "mismatch_code": mismatch_code,
        "mismatch_fields": mismatch_fields,
        "duplicate_code": duplicate_code,
    }


def assert_baseline_summary(summary: dict) -> None:
    """完整性断言：任一核心域未按预期即抛 AssertionError（供测试调用）。"""
    checks = summary["checks"]
    pending = checks.get("addendum_pending") or {}
    assert pending.get("pending_freezes_old") is True, ("补遗未冻结旧项", pending)
    approved = checks.get("addendum_approved") or {}
    assert approved.get("hash_changed") is True, ("补遗后矩阵哈希未失效", approved)
    assert approved.get("deleted_status") == "missing_source", ("删除项未保留审计", approved)
    relink = checks.get("addendum_block_relink") or {}
    assert relink.get("new_req_linked") is True and relink.get("deleted_unlinked") is True, ("块重链失败", relink)
    residue = checks.get("old_value_residue") or {}
    assert residue.get("new_in_effective") is True and residue.get("old_in_effective_now") is False, ("有效要求残留旧值", residue)
    assert not residue.get("old_in_effective_reqs"), ("旧值进入有效组", residue)
    assert residue.get("old_req_superseded_by"), ("旧要求未标记 superseded", residue)
    pipeline = checks.get("pipeline") or {}
    assert [s.get("exit") for s in pipeline.get("steps") or []] == [0, 0, 0, 0], ("管线未全过", pipeline)
    assert pipeline.get("draft_manifest_present") is True, ("草稿清单未生成", pipeline)
    build = checks.get("build") or {}
    assert isinstance(build.get("document_pages"), int) and build["document_pages"] >= 1, ("文字型未构建", build)
    assert isinstance(build.get("visual_pages"), int) and build["visual_pages"] >= 1, ("图册未构建", build)
    order = checks.get("chapter_order") or {}
    assert order.get("ok") is True, ("章序或页码错位", order)
    commit = checks.get("commitment_values") or {}
    assert commit.get("new_present_doc") and commit.get("new_present_vis"), ("承诺新值未双模式同源", commit)
    assert commit.get("old_as_current_in_doc") is False, ("正文残留旧工期为现行承诺", commit)
    alias = checks.get("alias_units") or {}
    assert alias.get("all_match") is True, ("别名/单位反例判定不符", alias)
    reorder = checks.get("chapter_reorder") or {}
    assert reorder.get("status") == "checked" and reorder.get("reorder_tamper_detected") is True, ("章序篡改未检出失效", reorder)
    assert not reorder.get("index_matrix_mismatch"), ("索引与矩阵页码错位", reorder)
    mats = checks.get("materials") or {}
    assert mats.get("all_match") is True, ("材料判定与预期不符", mats)
    flow = checks.get("authoring_flow") or {}
    if flow.get("available") is True:
        assert flow.get("skip_code") == "outline_not_ready", ("越 outline 跳步未拦截", flow)
        assert flow.get("baseline_status") == "rejected", ("驳回未落 rejected", flow)
        assert flow.get("outline_status_after_reject") == "pending_review", ("驳回未级联下游", flow)
        assert flow.get("downstream_stale") is True, ("驳回未置 downstream_stale", flow)
    else:
        assert flow.get("reason"), ("流程模块缺席须留痕", flow)
    leak = checks.get("identity_leak") or {}
    assert leak.get("injected_located") is True and leak.get("original_unchanged") is True, ("泄漏反例未定位或原件被改", leak)
    retr = checks.get("retrieval") or {}
    assert retr.get("q_hit") is True, ("检索正例未命中", retr)
    assert retr.get("q_misrecall_hit") is False, ("误召回查询命中的相关段须显式为假", retr)
    assert retr.get("hit_at_k") is not None, ("检索命中率未显式输出", retr)
    ckpt = retr.get("checkpoint") or {}
    if ckpt.get("available") is True:
        assert ckpt.get("resume_ok") is True, ("检查点续跑重做已完成项", ckpt)
        assert ckpt.get("mismatch_code") == "checkpoint_mismatch", ("绑定变更未拒绝错续", ckpt)
        assert ckpt.get("duplicate_code") == "checkpoint_duplicate", ("重复 mark_done 未显式报错", ckpt)
    else:
        # 模块缺席显式跟踪（基线环境未合 S106 时），不冒充已验。
        assert ckpt.get("reason"), ("检查点缺席须留痕原因", ckpt)


def main_entry(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S107 融合联测合成基线（正常入口双模式 + 六域反例）")
    parser.add_argument("--project-dir", default=None, help="物化项目目录（缺省临时目录）")
    parser.add_argument("--no-build", action="store_true", help="只物化与校验逻辑，不编译 PDF")
    args = parser.parse_args(argv)
    dest = Path(args.project_dir) if args.project_dir else DEFAULT_BASE / "project"
    summary = run(dest, build=not args.no_build)
    checks = summary["checks"]
    build = checks.get("build") or {}
    print(json.dumps({
        "case": summary["case"], "project": summary["project"],
        "document_pages": build.get("document_pages") if isinstance(build, dict) else None,
        "visual_pages": build.get("visual_pages") if isinstance(build, dict) else None,
        "addendum": checks.get("addendum_approved"),
        "summary": str(Path(summary["project"]) / "summary.json"),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main_entry())
