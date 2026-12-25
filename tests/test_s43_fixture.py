"""S43 合成验收夹具：招标正文 + 两轮补遗 + 跨页评分表 + 图纸/清单索引。

全部合成文本（UTF-8），不读私有资料。金标准 GOLD 为手工逐项清单；
candidates_for_stats 故意漏提 1 条、错提 1 条、页码错误 1 条，
供 compare_with_gold 统计断言使用。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tenderblueprint.workflow.state import init_project

TENDER_ID = "src-tender"
ADD1_ID = "src-addendum-1"
ADD2_ID = "src-addendum-2"
DRAW1_ID = "src-drawing-1"
DRAW2_ID = "src-drawing-2"
BOQ_ID = "src-boq"

TENDER_PAGES = {
    1: (
        "3.1 施工组织设计应设置施工方案、进度计划与资源配置章节。"
        "3.2 暗标技术标不得出现投标人名称标识。"
        "4.1 施工总工期为90日历天。"
        "5.1 屋面防水不得采用防水卷材施工。"
        "7.1 现场安全文明施工应设置封闭围挡与扬尘控制措施。"
    ),
    2: "6.1 正文型文件不得超过30页。8.1 人员资格证书应另册提交审查。",
    3: "评分表（续下页）序号1 施工方案 10分 方案完整先进得满分。",
    4: "评分表续表 序号2 进度计划 20分 计划合理可执行。序号3 工程质量 10分 质量体系完整。",
    5: "附则 本合成夹具其余页面无评分条目。",
    6: "附则结束。",
}
ADD1_PAGES = {
    1: "补遗一：施工方案满分由10分修改为6分，请按修改后分值编制。",
}
ADD2_PAGES = {
    1: "补遗二：取消施工方案评分项，该项不再计分。",
}

# 手工金标准：id / source / locator(clause 或 table+row) / page / excerpt / class
GOLD = [
    {"gold_id": "g-org", "source_id": TENDER_ID, "clause": "3.1", "page": 1,
     "excerpt": "施工组织设计应设置施工方案、进度计划与资源配置章节",
     "class": "technical_mandatory", "req_id": "req-org"},
    {"gold_id": "g-anon", "source_id": TENDER_ID, "clause": "3.2", "page": 1,
     "excerpt": "暗标技术标不得出现投标人名称标识",
     "class": "disqualifying", "req_id": "req-anon"},
    {"gold_id": "g-duration", "source_id": TENDER_ID, "clause": "4.1", "page": 1,
     "excerpt": "施工总工期为90日历天",
     "class": "technical_mandatory", "req_id": "req-duration"},
    {"gold_id": "g-roof", "source_id": TENDER_ID, "clause": "5.1", "page": 1,
     "excerpt": "屋面防水不得采用防水卷材施工",
     "class": "technical_mandatory", "req_id": "req-roof"},
    {"gold_id": "g-format", "source_id": TENDER_ID, "clause": "6.1", "page": 2,
     "excerpt": "正文型文件不得超过30页",
     "class": "format", "req_id": "req-format"},
    {"gold_id": "g-safety", "source_id": TENDER_ID, "clause": "7.1", "page": 1,
     "excerpt": "现场安全文明施工应设置封闭围挡与扬尘控制措施",
     "class": "general", "req_id": "req-safety"},
    {"gold_id": "g-personnel", "source_id": TENDER_ID, "clause": "8.1", "page": 2,
     "excerpt": "人员资格证书应另册提交审查",
     "class": "separate", "req_id": "req-personnel"},
    {"gold_id": "g-scheme", "source_id": TENDER_ID, "table": "scoring-t1", "row": 1,
     "page": 3, "excerpt": "施工方案 10分", "class": "scoring", "req_id": "req-scheme"},
    {"gold_id": "g-schedule", "source_id": TENDER_ID, "table": "scoring-t1", "row": 2,
     "page": 4, "excerpt": "进度计划 20分", "class": "scoring", "req_id": "req-schedule"},
    {"gold_id": "g-quality", "source_id": TENDER_ID, "table": "scoring-t1", "row": 3,
     "page": 4, "excerpt": "工程质量 10分", "class": "scoring", "req_id": "req-quality"},
]


def gold_candidates() -> list[dict]:
    """金标准对应的规范有效要求候选（新契约字段）。"""
    extra = {
        "req-org": ("technical_mandatory", "must", "施工组织设计", "技术标正文", []),
        "req-anon": ("disqualifying", "must_not", "暗标标识", "暗标技术标", []),
        "req-duration": ("technical_mandatory", "must", "施工总工期", "90日历天", []),
        "req-roof": ("technical_mandatory", "must_not", "屋面防水", "屋面工程", []),
        "req-format": ("format", "must", "正文页限", "正文型文件", []),
        "req-safety": ("general", "must", "安全文明施工", "现场", []),
        "req-personnel": ("separate", "must", "人员资格", "另册", []),
        "req-scheme": ("scoring", "must", "施工方案", "评分表", ["crit-scheme"]),
        "req-schedule": ("scoring", "must", "进度计划", "评分表", ["crit-schedule"]),
        "req-quality": ("scoring", "must", "工程质量", "评分表", ["crit-quality"]),
    }
    out: list[dict] = []
    for gold in GOLD:
        klass, obligation, obj, scope, refs = extra[gold["req_id"]]
        locator: dict = {"page": gold["page"]}
        if "clause" in gold:
            locator["clause"] = gold["clause"]
        if "table" in gold:
            locator.update(table=gold["table"], row=gold["row"], col=3)
        if gold["req_id"] in ("req-schedule", "req-quality"):
            locator["continued_from"] = "scoring-t1@p3"
        cand: dict = {
            "req_id": gold["req_id"],
            "source_id": gold["source_id"],
            "source_version": "v1",
            "locator": locator,
            "excerpt": gold["excerpt"],
            "text": gold["excerpt"],
            "class": klass,
            "obligation": obligation,
            "object": obj,
            "scope": scope,
            "exceptions": [],
            "criterion_refs": refs,
            "review_status": "verified",
            "evidence_ids": [],
            "target_section": obj if klass != "scoring" else obj,
        }
        if gold["req_id"] == "req-scheme":
            cand.update(score_value=10, score_range={"low": 10, "high": 10})
        elif gold["req_id"] == "req-schedule":
            cand.update(score_value=20, score_range={"low": 20, "high": 20})
        elif gold["req_id"] == "req-quality":
            cand.update(score_value=None, score_range={"low": 0, "high": 10})
        out.append(cand)
    return out


def candidates_for_stats() -> list[dict]:
    """漏提 g-safety、错提 1 条、g-org 页码写错（第1页误写第2页）。"""
    cands = [dict(c, locator=dict(c["locator"])) for c in gold_candidates()]
    cands = [c for c in cands if c["req_id"] != "req-safety"]  # 漏提
    for cand in cands:
        if cand["req_id"] == "req-org":
            cand["locator"]["page"] = 2  # 页码错误（金标准第1页）
    cands.append({
        "req_id": "req-bogus", "source_id": TENDER_ID, "source_version": "v1",
        "locator": {"page": 5, "clause": "9.9"},
        "excerpt": "不存在于金标准的额外条款应当被统计为错提",
        "text": "不存在于金标准的额外条款应当被统计为错提",
        "class": "general", "obligation": "must", "object": "额外条款",
        "scope": "全文", "exceptions": [], "criterion_refs": [],
        "review_status": "pending_review",
    })
    return cands


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_pages(root: Path, source_id: str, pages: dict[int, str]) -> list[dict]:
    entries = []
    for page, content in sorted(pages.items()):
        rel = root / "analysis" / "text" / source_id / f"p{page:04d}.txt"
        rel.parent.mkdir(parents=True, exist_ok=True)
        rel.write_text(content, encoding="utf-8")
        entries.append({
            "page": page, "chars": len(content),
            "text_path": rel.relative_to(root).as_posix(),
        })
    return entries


def make_project(tmp_path: Path) -> Path:
    """最小项目：正文/两补遗/两图纸索引/一份清单 + 要求与评分登记。"""
    root = Path(tmp_path)
    init_project(root, name="S43合成项目")
    sources = [
        {"source_id": TENDER_ID, "path": "input/tender.txt", "type": "txt",
         "sha256": _sha(b"s43-tender-v1"), "page_count": 6, "status": "registered",
         "version": "v1"},
        {"source_id": ADD1_ID, "path": "input/addendum-1.txt", "type": "txt",
         "sha256": _sha(b"s43-addendum-1"), "page_count": 1, "status": "registered",
         "version": "v1"},
        {"source_id": ADD2_ID, "path": "input/addendum-2.txt", "type": "txt",
         "sha256": _sha(b"s43-addendum-2"), "page_count": 1, "status": "registered",
         "version": "v1"},
        {"source_id": DRAW1_ID, "path": "input/drawing-1.png", "type": "image",
         "sha256": _sha(b"s43-drawing-1"), "page_count": 1, "status": "registered"},
        {"source_id": DRAW2_ID, "path": "input/drawing-2.png", "type": "image",
         "sha256": _sha(b"s43-drawing-2"), "page_count": 1, "status": "registered"},
        {"source_id": BOQ_ID, "path": "input/boq.xlsx", "type": "xlsx",
         "sha256": _sha(b"s43-boq"), "page_count": 0, "status": "registered"},
    ]
    write_json(root / "data" / "sources.json", sources)
    (root / "input").mkdir(parents=True, exist_ok=True)
    (root / "input" / "tender.txt").write_text("合成招标正文", encoding="utf-8")
    index_sources = []
    for sid, pages in ((TENDER_ID, TENDER_PAGES), (ADD1_ID, ADD1_PAGES), (ADD2_ID, ADD2_PAGES)):
        page_count = next(s["page_count"] for s in sources if s["source_id"] == sid)
        index_sources.append({
            "source_id": sid, "path": f"input/{sid}.txt", "type": "txt",
            "page_count": page_count, "pages": _write_pages(root, sid, pages),
        })
    write_json(root / "analysis" / "index.json", {"sources": index_sources})
    write_json(root / "analysis" / "drawings-index.json", [
        {"drawing_id": "dwg-1", "source_id": DRAW1_ID, "building": "1#楼",
         "discipline": "architecture", "sheet": "A-101 屋面平面"},
        {"drawing_id": "dwg-2", "source_id": DRAW2_ID, "building": "1#楼",
         "discipline": "architecture", "sheet": "A-102 进度说明"},
    ])
    write_json(root / "data" / "boq_items.json", [
        {"item_id": "boq-1", "code": "010902001", "description": "屋面防水工程",
         "quantity": 1200, "unit": "m2", "source_id": BOQ_ID,
         "drawing_refs": ["dwg-1"]},
    ])
    legacy = {
        "req-org": ("MAND", True, None), "req-anon": ("DISQ", True, None),
        "req-duration": ("MAND", True, None), "req-roof": ("MAND", True, None),
        "req-format": ("FORMAT", False, None), "req-safety": ("REQ", False, None),
        "req-personnel": ("OTHER", False, None),
        "req-scheme": ("SCORE", False, 10), "req-schedule": ("SCORE", False, 20),
        "req-quality": ("SCORE", False, None),
    }
    requirements = []
    for cand in gold_candidates():
        category, mandatory, max_score = legacy[cand["req_id"]]
        rec: dict = {
            "req_id": cand["req_id"], "text": cand["text"], "category": category,
            "mandatory": mandatory, "applicability": "applicable", "status": "open",
            "source_id": TENDER_ID, "locator": cand["locator"], "version": "1",
            "evidence_ids": [], "target_section": cand["target_section"],
            "object": cand["object"], "scope": cand["scope"],
            "criterion_refs": cand["criterion_refs"],
        }
        if max_score is not None:
            rec["max_score"] = max_score
        requirements.append(rec)
    write_json(root / "data" / "requirements.json", requirements)
    digest = _sha(b"s43-tender-v1")
    write_json(root / "data" / "evidence.json", [
        {"evidence_id": "ev-scheme", "source_id": TENDER_ID,
         "source_sha256": digest, "locator": {"page": 3, "table": "scoring-t1", "row": 1},
         "excerpt": "施工方案 10分", "review_status": "verified"},
        {"evidence_id": "ev-schedule", "source_id": TENDER_ID,
         "source_sha256": digest, "locator": {"page": 4, "table": "scoring-t1", "row": 2},
         "excerpt": "进度计划 20分", "review_status": "verified"},
    ])
    write_json(root / "data" / "criteria.json", [
        {"criterion_id": "crit-scheme", "rule_text": "施工方案", "max_score": 10,
         "kind": "subjective", "evidence_ids": ["ev-scheme"], "status": "scored",
         "score_low": 10, "score_high": 10},
        {"criterion_id": "crit-schedule", "rule_text": "进度计划", "max_score": 20,
         "kind": "subjective", "evidence_ids": ["ev-schedule"], "status": "scored",
         "score_low": 20, "score_high": 20},
        {"criterion_id": "crit-quality", "rule_text": "工程质量", "max_score": 10,
         "kind": "subjective", "evidence_ids": [], "status": "needs_evidence"},
    ])
    write_json(root / "data" / "scoring_rules.json",
               {"declared_total": 40, "precision": 2, "groups": []})
    write_json(root / "data" / "engineering_facts.json", [
        {"fact_id": "roof_material", "value": "防水卷材", "unit": "",
         "status": "confirmed", "source_ids": [DRAW1_ID], "evidence_ids": [],
         "subject": "屋面防水材料"},
        {"fact_id": "duration_calendar_days", "value": 90, "unit": "日历天",
         "status": "confirmed", "source_ids": [TENDER_ID], "evidence_ids": []},
        {"fact_id": "duration_working_days", "value": 90, "unit": "工作日",
         "status": "inferred", "source_ids": [DRAW2_ID], "evidence_ids": [],
         "subject": "施工工期"},
    ])
    return root


def write_addendum_batch1(root: Path) -> Path:
    path = root / "addendum-1.json"
    write_json(path, {
        "batch": "add-1", "sequence": 1, "source_id": ADD1_ID,
        "addendums": [{
            "source_id": ADD1_ID,
            "base_requirement_id": "req-scheme",
            "locator": {"page": 1, "clause": "补遗一"},
            "excerpt": "施工方案满分由10分修改为6分",
            "action": "replace",
            "new_text": "施工方案 6分 方案完整先进",
            "category": "SCORE",
            "max_score": 6,
        }],
    })
    return path


def write_addendum_batch2(root: Path, scheme_req_id: str) -> Path:
    path = root / "addendum-2.json"
    write_json(path, {
        "batch": "add-2", "sequence": 2, "source_id": ADD2_ID,
        "addendums": [{
            "source_id": ADD2_ID,
            "supersedes": scheme_req_id,
            "locator": {"page": 1, "clause": "补遗二"},
            "excerpt": "取消施工方案评分项，该项不再计分",
            "action": "delete",
        }],
    })
    return path


def snapshot_facts() -> dict:
    return {
        "region": {"value": "上海市", "source_id": TENDER_ID, "review_status": "verified"},
        "engineering_type": {"value": "住宅建筑", "source_id": TENDER_ID, "review_status": "verified"},
        "construction_nature": {"value": "新建", "source_id": TENDER_ID, "review_status": "verified"},
        "purpose": "住宅",
        "baseline_date": {"value": "2026-12-01", "source_id": TENDER_ID, "review_status": "verified"},
        "transition_clause": "适用过渡条款甲",
        "mode": "document",
        "page_limit": {"value": 30, "source_id": TENDER_ID, "review_status": "verified"},
    }


def composition_facts() -> dict:
    return {
        "project_id": "s43-synthetic",
        "title": "S43合成项目技术标",
        "bid_mode": "anonymous",
        "synthetic": True,
        "duration_calendar_days": {"value": 90, "source_id": TENDER_ID, "evidence_id": "ev-duration"},
        "duration_working_days": {"value": 90, "source_id": DRAW2_ID, "evidence_id": "ev-schedule"},
        "roof_material": "防水卷材",
        "page_limit_preference": 50,
        "assertions": [
            {"subject": "屋面防水材料", "value": "防水卷材",
             "source_id": DRAW1_ID, "evidence_id": "ev-drawing-1"},
            {"subject": "屋面防水材料", "value": "防水涂料",
             "source_id": BOQ_ID, "evidence_id": "ev-boq-1"},
        ],
    }
