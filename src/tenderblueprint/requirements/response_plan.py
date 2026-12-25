import json
import math
import re
from pathlib import Path

from ..evaluation.scoring import Criterion, GroupRule, score_criteria
from ..typesetting.build_inputs import digest
from ..workflow.state import safe_project_path


def _excerpt(path, anchor):
    from pypdf import PdfReader

    if path.suffix.lower() == ".xlsx":
        import openpyxl
        book = openpyxl.load_workbook(path, data_only=True)
        try:
            sheet = book[anchor["sheet"]]
            cell = anchor["cell"]
            for area in sheet.merged_cells.ranges:
                if cell in area:
                    cell = area.start_cell.coordinate
                    break
            value = sheet[cell].value
            return "" if value is None else str(value)
        finally:
            book.close()
    if path.suffix.lower() == ".pdf":
        pages = PdfReader(path).pages
        read = lambda n: pages[n - 1].extract_text() or ""
    elif path.suffix.lower() in (".txt", ".md"):
        pages = path.read_text(encoding="utf-8-sig").split("\f")
        read = lambda n: pages[n - 1]
    else:
        raise ValueError("资料需补录")
    start = anchor.get("page", 1)
    end = anchor.get("end_page", start)
    if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(pages):
        raise ValueError("页码越界")
    return "\n".join(read(n) for n in range(start, end + 1))


def reconcile(root: Path, documents: list[dict]) -> dict:
    from pypdf.errors import PyPdfError
    from zipfile import BadZipFile

    active, history, pending, seen, inputs = {}, [], [], {}, {}
    for doc in documents:
        rel = doc["path"]
        source = safe_project_path(root, rel)
        ref = {"path": rel, "version": doc["version"], "kind": doc["kind"]}
        if not source.is_file() or digest(source) != doc["sha256"]:
            pending.append(dict(ref, reason="source_changed"))
            continue
        inputs[rel] = doc["sha256"]
        if not doc.get("entries"):
            pending.append(dict(ref, reason="unread_material"))
        for row in doc.get("entries", []):
            key, rid = row["event_id"], row["req_id"]
            event = dict(row, source=ref)
            if key in seen:
                if seen[key] != event:
                    pending.append(dict(event, reason="event_conflict"))
                continue
            seen[key] = event
            anchor = row.get("anchor", {})
            try:
                if source.suffix.lower() in (".dxf", ".dwg"):
                    from ..ingest.cad_cli import cad_excerpt
                    original = cad_excerpt(root, rel, doc["sha256"], anchor, inputs)
                else:
                    original = _excerpt(source, anchor)
            except (ValueError, TypeError, KeyError, ImportError, OSError, PyPdfError, BadZipFile):
                pending.append(dict(event, reason="unread_material"))
                continue
            quote = anchor.get("excerpt", "").strip()
            if (not quote or "".join(quote.split()) not in "".join(original.split())
                    or row.get("verified") is not True or row.get("ambiguous")):
                pending.append(dict(event, reason="anchor_unverified"))
                continue
            op = row.get("operation", "add")
            old = active.get(rid)
            if op == "add" and old:
                reason = "score_conflict" if old.get("score") != row.get("score") else "duplicate_requirement"
                pending.append(dict(event, reason=reason))
                continue
            if op not in ("replace", "delete", "add") or (
                op != "add" and (not old or row.get("previous") != old["event_id"])
            ):
                pending.append(dict(event, reason="version_conflict"))
                continue
            if op != "delete" and row.get("category") not in ("mandatory", "score", "format"):
                pending.append(dict(event, reason="category_unknown"))
                continue
            if op != "delete" and row.get("category") == "score":
                value = row.get("score")
                scores = re.findall(r"(\d+(?:\.\d+)?)\s*分", quote)
                if (type(value) not in (int, float) or not math.isfinite(value) or value < 0
                        or scores and {float(n) for n in scores} != {value}
                        or not scores and not re.search(rf"(?<![\d.]){re.escape(str(value))}(?![\d.])", quote)):
                    pending.append(dict(event, reason="score_conflict"))
                    continue
            if old:
                history.append(dict(active.pop(rid), superseded_by=event))
            if op != "delete":
                active[rid] = event
    return {"active": active, "history": history, "pending": pending, "inputs": inputs}


def response_index(root, plan, block_pages, page_texts):
    rows, criteria = [], []
    evidence = json.loads((root / "data/evidence.json").read_bytes())
    if isinstance(evidence, dict):
        evidence = evidence["items"]
    verified = {e["evidence_id"] for e in evidence if e.get("review_status") == "verified"}
    contents = ["".join(t.split()) for t in page_texts]
    for rid, req in plan["register"]["active"].items():
        links = [b for b in plan["blocks"] if rid in b["req_ids"]]
        pages, missing, chapters = set(), [], set()
        for b in links:
            bid = b["block_id"]
            chapters.add(b["chapter_id"])
            locations = block_pages.get(bid, set())
            body = "".join(b["text"].split())
            if (len(body) < 12 or body == "".join(b["title"].split()) or not locations
                    or any(not 1 <= p <= len(contents) or body not in contents[p-1] for p in locations)
                    or not b["evidence_ids"] or not set(b["evidence_ids"]) <= verified):
                missing.append(bid)
            else:
                pages.update(locations)
        scoring = req["category"] == "score"
        if scoring:
            criteria.append(Criterion(rid, req["score"], group=req.get("group")))
        rows.append({"req_id": rid, "category": req["category"], "required": not scoring,
                     "chapters": sorted(chapters), "blocks": [b["block_id"] for b in links],
                     "evidence_ids": sorted({e for b in links for e in b["evidence_ids"]}),
                     "owner": req.get("owner"), "budget": req.get("budget"), "source": req["source"],
                     "anchor": req["anchor"], "pages": sorted(pages), "missing": missing,
                     "complete": bool(pages and not missing and req.get("owner")
                                      and type(req.get("budget")) is int and req["budget"] > 0),
                     "over_budget": len(pages) > (req.get("budget") or 0)})
    groups = [GroupRule(**item) for item in plan["groups"]]
    scoring = score_criteria(criteria, groups) if criteria else None
    issues = scoring.issues if scoring else []
    return {"rows": rows, "total_max": scoring.total_max if scoring else 0, "score_issues": issues,
            "blockers": bool(plan["register"]["pending"])
            or any(issue["severity"] in ("blocker", "error") for issue in issues)
            or any(r["required"] and not r["complete"] for r in rows)}
