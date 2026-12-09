"""招标响应矩阵与覆盖诊断。

确定性部分：
- 强制/评分项是否有内容块响应、证据是否为空
- 否决（DISQ）项状态、冲突/待澄清/缺资料汇总
- 输出 JSON 与 CSV，供内部评审与 Excel 使用

语义判断（条款是否真正满足）仍由 Agent/专业人员复核，不由本模块打分。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)

COVERED_STATUS = {"addressed", "verified", "waived"}
CONFLICT_OPEN = {"open", "blocked"}
QUESTION_OPEN = {"open", "asked", "blocked"}


def _items(root: Path, filename: str) -> list[dict]:
    path = root / "data" / filename
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    return data if isinstance(data, list) else []


def build_response_matrix(project_dir: Path) -> dict:
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="analyze"):
        state = load_state(root)
        requirements = _items(root, "requirements.json")
        criteria = _items(root, "criteria.json")
        blocks = _items(root, "content_blocks.json")
        conflicts = _items(root, "conflicts.json")
        questions = _items(root, "open_questions.json")
        missing = _items(root, "missing_data.json")
        boq_items = _items(root, "boq_items.json")
        units = _items(root, "units.json")

        req_blocks: dict[str, list[str]] = {}
        crit_blocks: dict[str, list[str]] = {}
        for block in blocks:
            bid = block.get("block_id", "")
            for rid in block.get("requirement_ids") or []:
                req_blocks.setdefault(rid, []).append(bid)
            for cid in block.get("criterion_ids") or []:
                crit_blocks.setdefault(cid, []).append(bid)

        rows: list[dict] = []
        unaddressed: list[dict] = []
        mandatory_total = 0
        mandatory_covered = 0
        for req in requirements:
            rid = req.get("req_id", "")
            covered = bool(req_blocks.get(rid)) and req.get("status") in COVERED_STATUS
            applicable = req.get("applicability") != "not_applicable"
            mandatory = bool(req.get("mandatory")) and applicable
            if mandatory:
                mandatory_total += 1
                if covered:
                    mandatory_covered += 1
                else:
                    unaddressed.append(
                        {
                            "req_id": rid,
                            "category": req.get("category"),
                            "status": req.get("status"),
                            "text": (req.get("text") or "")[:160],
                        }
                    )
            rows.append(
                {
                    "kind": "requirement",
                    "id": rid,
                    "category": req.get("category"),
                    "max_score": None,
                    "mandatory": req.get("mandatory"),
                    "status": req.get("status"),
                    "covered": covered,
                    "target": req.get("target_section") or "",
                    "content_blocks": req_blocks.get(rid, []),
                    "evidence_ids": req.get("evidence_ids") or [],
                    "notes": "",
                }
            )

        criteria_total = 0
        criteria_covered = 0
        criteria_without_evidence: list[str] = []
        for crit in criteria:
            cid = crit.get("criterion_id", "")
            criteria_total += 1
            covered = bool(crit_blocks.get(cid)) or crit.get("status") in ("scored", "rechecked")
            if covered:
                criteria_covered += 1
            if not (crit.get("evidence_ids") or []):
                criteria_without_evidence.append(cid)
            rows.append(
                {
                    "kind": "criterion",
                    "id": cid,
                    "category": "SCORE",
                    "max_score": crit.get("max_score"),
                    "mandatory": None,
                    "status": crit.get("status"),
                    "covered": covered,
                    "target": crit.get("chapter_id") or "",
                    "content_blocks": crit_blocks.get(cid, []),
                    "evidence_ids": crit.get("evidence_ids") or [],
                    "notes": (crit.get("rule_text") or "")[:160],
                }
            )

        open_disq = [
            {
                "req_id": r.get("req_id"),
                "status": r.get("status"),
                "text": (r.get("text") or "")[:160],
            }
            for r in requirements
            if r.get("category") == "DISQ" and r.get("status") not in COVERED_STATUS
        ]
        open_conflicts = [c for c in conflicts if c.get("status") in CONFLICT_OPEN]
        blocking_questions = [
            q for q in questions if q.get("blocking") and q.get("status") in QUESTION_OPEN
        ]
        missing_items = [m for m in missing if m.get("status") in ("missing", "requested")]

        quantity_missing = [
            b.get("item_id")
            for b in boq_items
            if b.get("quantity") is None
        ]
        quantity_invalid = [
            b.get("item_id")
            for b in boq_items
            if isinstance(b.get("quantity"), (int, float)) and b.get("quantity") < 0
        ]
        code_counts: dict[str, int] = {}
        for b in boq_items:
            code = b.get("code")
            if code:
                code_counts[code] = code_counts.get(code, 0) + 1
        duplicate_boq_codes = sorted(code for code, count in code_counts.items() if count > 1)
        unit_symbols = set()
        for unit in units:
            symbol = unit.get("symbol")
            if symbol:
                unit_symbols.add(symbol)
            for alias in unit.get("aliases") or []:
                unit_symbols.add(alias)
        boq_unknown_units = sorted(
            {
                b.get("unit")
                for b in boq_items
                if b.get("unit") and b.get("unit") not in unit_symbols
            }
        ) if unit_symbols else []

        blockers = bool(
            unaddressed or open_disq or open_conflicts or blocking_questions
        )
        report = {
            "generated_at": utc_now(),
            "project_id": state.get("project_id"),
            "summary": {
                "requirements": len(requirements),
                "criteria": len(criteria),
                "content_blocks": len(blocks),
                "mandatory_total": mandatory_total,
                "mandatory_covered": mandatory_covered,
                "mandatory_coverage": round(
                    mandatory_covered / mandatory_total, 4
                ) if mandatory_total else None,
                "criteria_covered": criteria_covered,
                "criteria_coverage": round(criteria_covered / criteria_total, 4)
                if criteria_total
                else None,
                "unaddressed_mandatory": len(unaddressed),
                "open_disq": len(open_disq),
                "criteria_without_evidence": len(criteria_without_evidence),
                "open_conflicts": len(open_conflicts),
                "blocking_questions": len(blocking_questions),
                "missing_items": len(missing_items),
                "boq_items": len(boq_items),
                "boq_quantity_missing": len(quantity_missing),
                "boq_quantity_invalid": len(quantity_invalid),
                "duplicate_boq_codes": len(duplicate_boq_codes),
                "unit_dictionary": len(units),
                "boq_unknown_units": len(boq_unknown_units),
                "blockers": blockers,
            },
            "unaddressed_mandatory": unaddressed,
            "open_disq": open_disq,
            "criteria_without_evidence": criteria_without_evidence,
            "open_conflicts": [c.get("conflict_id") for c in open_conflicts],
            "blocking_questions": [q.get("question_id") for q in blocking_questions],
            "missing_items": [m.get("missing_id") for m in missing_items],
            "boq_quantity_missing": quantity_missing,
            "boq_quantity_invalid": quantity_invalid,
            "duplicate_boq_codes": duplicate_boq_codes,
            "boq_unknown_units": boq_unknown_units,
            "rows": rows,
        }

        analysis_dir = root / "analysis"
        analysis_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(analysis_dir / "response-matrix.json", report)
        atomic_write_json(analysis_dir / "coverage.json", report["summary"])
        _write_csv(analysis_dir / "response-matrix.csv", rows)

        stage = state.setdefault("stages", {}).setdefault(
            "analysis",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if blockers else "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        stage["artifacts"] = [
            {"artifact_id": "response-matrix", "path": "analysis/response-matrix.json"},
            {"artifact_id": "response-matrix-csv", "path": "analysis/response-matrix.csv"},
            {"artifact_id": "coverage", "path": "analysis/coverage.json"},
        ]
        save_state(root, state)
        return report


def _write_csv(path: Path, rows: list[dict]) -> None:
    fields = [
        "kind",
        "id",
        "category",
        "max_score",
        "mandatory",
        "status",
        "covered",
        "target",
        "content_blocks",
        "evidence_ids",
        "notes",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            record = dict(row)
            record["content_blocks"] = ";".join(row.get("content_blocks") or [])
            record["evidence_ids"] = ";".join(row.get("evidence_ids") or [])
            writer.writerow({key: record.get(key) for key in fields})
