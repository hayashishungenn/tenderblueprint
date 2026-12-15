"""S74 B组本机实跑驱动：只读已有文本与校对批，离线处理后只回脱敏统计。

输入（全部本机私有，脚本内读取，禁止回传正文给代理）：
- 主工作树 out/私有资料库/工程书籍 下 Markdown（以 pdf-page 标记
  切分物理页），或显式 --markdown-root 指向的合成/私有目录；
- 可选 b2-proof 修订/待核 JSONL 与留验/隔离页清单（调用方显式路径）。

输出：D:\\tenderblueprint\\out\\仓颉蒸馏\\books/<batch>/ 私有批次
（manifest/sources/coverage/candidates/verified/needs-review/
overview/pipeline-state + .cangjie Bundle）。仓内只看 stdout 脱敏
计数与结论。严守：不 OCR、不重跑原始 DOCX/PDF、不改原文、不联网。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = _REPO_ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from tenderblueprint.distill.cj_books import (  # noqa: E402
    VERSION, block_match_keys, extract_candidates, inventory_snapshot,
    overview_rows, page_coverage, proof_index, proof_matches, sha256_obj,
    usable_blocks, verify_candidate,
)
from tenderblueprint.distill.cj_books_bundle import build_bundle, render_card  # noqa: E402
from tenderblueprint.distill.library_exchange import write_jsonl_atomic  # noqa: E402

_PAGE_RE = re.compile(r"pdf-page[:：]?\s*(\d+)", re.IGNORECASE)
_HEADING_RE = re.compile(r"^(#{1,6}\s+.+|第[一二三四五六七八九十百0-9]+[章节篇部].*|\d+(?:\.\d+){0,3}\s+\S.*)$")
_EXCLUDE_DIRS = {"目录页", "工具", "附件", "生成物", "__pycache__", ".git"}


def _default_books_root() -> Path:
    main_root = Path("D:/tenderblueprint")
    return main_root / "out" / "私有资料库" / "工程书籍"


def _default_out_root() -> Path:
    main_root = Path("D:/tenderblueprint")
    return main_root / "out" / "仓颉蒸馏" / "books"


def _load_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _load_review_texts(base: Path, held: set[str]) -> dict[str, str]:
    q = base / "book-workspace" / "s38" / "queue.sqlite"
    if not q.is_file():
        return {}
    con = sqlite3.connect(f"file:{q}?mode=ro", uri=True)
    out: dict[str, str] = {}
    try:
        for pid, status, raw in con.execute("SELECT id, status, record FROM pages"):
            if status != "review" or str(pid) in held:
                continue
            rec = json.loads(raw)
            resp = rec.get("response")
            text = resp.get("response", "") if isinstance(resp, dict) else (resp if isinstance(resp, str) else "")
            if isinstance(text, str) and text.strip():
                out[str(pid)] = text
    finally:
        con.close()
    return out


def collect_markdown_books(root: Path) -> tuple[list[dict], list[dict]]:
    """枚举工程书籍 Markdown：pdf-page 切页，物理页从1连续核对。

    返回 (books, pages) 内存结构，字段与 s28 清册同形（脱敏统计用），
    含 blocks 文本（仅本机内存）；调用方不得打印正文。
    """
    books: list[dict] = []
    pages: list[dict] = []
    files = sorted(p for p in root.rglob("*.md") if not (set(p.relative_to(root).parts) & _EXCLUDE_DIRS)) if root.is_dir() else []
    for idx, path in enumerate(files, start=1):
        rel = path.relative_to(root).as_posix() if root.is_dir() else path.name
        raw = path.read_text(encoding="utf-8", errors="replace")
        page_marks = [(m.start(), int(m.group(1))) for m in _PAGE_RE.finditer(raw)]
        digest = None
        import hashlib
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        source_id = f"dst-{digest[:12]}"
        book_pages: list[dict] = []
        toc: list[dict] = []
        if page_marks:
            bounds = page_marks + [(len(raw), None)]
            seen_pages: set[int] = set()
            for i in range(len(page_marks)):
                start, pno = page_marks[i]
                end = bounds[i + 1][0] if i + 1 < len(bounds) else len(raw)
                body = raw[start:end]
                lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
                blocks: list[dict] = []
                ordinal = 0
                for line in lines:
                    if _PAGE_RE.search(line) and len(line) < 40:
                        continue
                    ordinal += 1
                    kind = "heading" if _HEADING_RE.match(line) else "paragraph"
                    if "|" in line and line.count("|") >= 2:
                        kind = "table_row"
                    blocks.append({
                        "block_id": f"{source_id}#p{pno}#b{ordinal:02d}",
                        "text": line,
                        "kind": kind,
                        "ordinal": ordinal,
                        "reading_order": ordinal,
                    })
                    if kind == "heading":
                        toc.append({"title": line[:80], "physical_page": pno, "printed_page": None, "source": "markdown_heading"})
                seen_pages.add(pno)
                book_pages.append({
                    "page_id": f"{source_id}#p{pno}",
                    "source_id": source_id,
                    "root_id": rel.split("/")[0] if "/" in rel else "root",
                    "page_no": pno,
                    "printed_page": None,
                    "status": "native_ok" if blocks else ("blank" if not lines else "native_ok"),
                    "blocks": blocks,
                })
            contiguous = sorted(seen_pages) == list(range(1, max(seen_pages, default=0) + 1))
        else:
            contiguous = False
            lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
            ordinal = 0
            blocks = []
            for line in lines:
                ordinal += 1
                kind = "heading" if _HEADING_RE.match(line) else "paragraph"
                blocks.append({"block_id": f"{source_id}#p1#b{ordinal:02d}", "text": line, "kind": kind, "ordinal": ordinal, "reading_order": ordinal})
                if kind == "heading":
                    toc.append({"title": line[:80], "physical_page": 1, "printed_page": None, "source": "markdown_heading"})
            book_pages.append({
                "page_id": f"{source_id}#p1", "source_id": source_id,
                "root_id": rel.split("/")[0] if "/" in rel else "root",
                "page_no": 1, "printed_page": None,
                "status": "native_ok" if blocks else "blank", "blocks": blocks,
            })
        books.append({
            "source_id": source_id,
            "root_id": book_pages[0]["root_id"] if book_pages else "root",
            "rel_path": rel,
            "sha256": digest,
            "page_count": len(book_pages),
            "toc_entries": toc,
            "contiguous": contiguous,
            "size_bytes": path.stat().st_size,
        })
        pages.extend(book_pages)
    return books, pages


def collect_proof(base: Path) -> tuple[list[dict], list[dict]]:
    for name in ("b2-proof",):
        d = base / "s66-s72" / "books" / name
        if d.is_dir():
            return _load_jsonl(d / "revision.jsonl"), _load_jsonl(d / "pending.jsonl")
    return [], []


def collect_held_isolated(base: Path) -> tuple[set[str], set[str]]:
    held: set[str] = set()
    isolated: set[str] = set()
    held_path = base / "distill-six" / "ocr" / "held.json"
    if held_path.is_file():
        data = json.loads(held_path.read_text(encoding="utf-8"))
        jobs = data.get("jobs") if isinstance(data, dict) else data
        for job in jobs or []:
            if isinstance(job, dict) and job.get("page_id"):
                held.add(str(job["page_id"]))
            elif isinstance(job, str):
                held.add(job)
    q = base / "book-workspace" / "s38" / "queue.sqlite"
    if q.is_file():
        con = sqlite3.connect(f"file:{q}?mode=ro", uri=True)
        try:
            for pid, status in con.execute("SELECT id, status FROM pages"):
                if status == "isolated":
                    isolated.add(str(pid))
        finally:
            con.close()
    return held, isolated


def remap_pdf_page_ids(books: list[dict], held: set[str], isolated: set[str], base: Path) -> tuple[set[str], set[str]]:
    """PDF 清册页 ID → Markdown 页 ID：按册 stem 对齐 + 物理页号平移。

    held/isolated 清单用 PDF 的 dst-* source_id；Markdown 册用其文件
    SHA 派生的另一组 dst-*。按归一化文件名 stem 一一配对后，以
    物理页号（#pN）重组为 Markdown 页 ID。配不上的条目丢弃并在
    manifest gaps 中显形（调用方以计数对账）。
    """
    inv_path = base / "book-workspace" / "s28" / "inventory.json"
    if not inv_path.is_file() or not (held or isolated):
        return held, isolated
    inv_books = json.loads(inv_path.read_text(encoding="utf-8")).get("books") or []

    def _stem(rel) -> str:
        name = Path(str(rel or "")).stem.lower()
        name = re.sub(r"\.baiduyun$", "", name)
        name = re.split(r"\.[^.]+$", name)[0] if "." in name else name
        return re.sub(r"[\s\-_()（）\[\]【】]+", "", name)

    by_stem: dict[str, list[dict]] = {}
    for ib in inv_books:
        s = _stem(ib.get("rel_path") or ib.get("file_name") or "")
        if s:
            by_stem.setdefault(s, []).append(ib)
    pdf_to_md: dict[str, str] = {}
    for book in books:
        for ib in by_stem.get(_stem(book.get("rel_path") or ""), []):
            pdf_to_md[str(ib.get("source_id"))] = str(book.get("source_id"))

    def _remap(ids: set[str]) -> set[str]:
        out: set[str] = set()
        for pid in ids:
            src, sep, tail = str(pid).partition("#")
            md = pdf_to_md.get(src)
            if md:
                out.add(md + (sep + tail if sep else ""))
        return out

    return _remap(held), _remap(isolated)


def pdf_book_map(books: list[dict], base: Path) -> dict[str, str]:
    """PDF source_id → Markdown source_id（册 stem 对齐），供 proof 册级对齐。"""
    inv_path = base / "book-workspace" / "s28" / "inventory.json"
    if not inv_path.is_file():
        return {}
    inv_books = json.loads(inv_path.read_text(encoding="utf-8")).get("books") or []

    def _stem(rel) -> str:
        name = Path(str(rel or "")).stem.lower()
        name = re.sub(r"\.baiduyun$", "", name)
        name = re.split(r"\.[^.]+$", name)[0] if "." in name else name
        return re.sub(r"[\s\-_()（）\[\]【】]+", "", name)

    by_stem: dict[str, list[dict]] = {}
    for ib in inv_books:
        s = _stem(ib.get("rel_path") or ib.get("file_name") or "")
        if s:
            by_stem.setdefault(s, []).append(ib)
    mapping: dict[str, str] = {}
    for book in books:
        for ib in by_stem.get(_stem(book.get("rel_path") or ""), []):
            mapping[str(ib.get("source_id"))] = str(book.get("source_id"))
    return mapping


def _atomic_json(path: Path, obj) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    payload = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    tmp.write_text(payload, encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    import hashlib
    return {"file": path.name, "bytes": len(payload.encode("utf-8")), "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest()}


def _atomic_md(path: Path, text: str) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    import hashlib
    return {"file": path.name, "bytes": len(text.encode("utf-8")), "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def run_pipeline(*, markdown_root: Path, out_root: Path, batch: str, base: Path | None, limit_books: int | None = None, drills: dict | None = None) -> dict:
    books, pages = collect_markdown_books(markdown_root)
    if limit_books is not None:
        keep = {b["source_id"] for b in books[:limit_books]}
        books = [b for b in books if b["source_id"] in keep]
        pages = [p for p in pages if p["source_id"] in keep]
    held, isolated = collect_held_isolated(base) if base else (set(), set())
    if base is not None:
        held, isolated = remap_pdf_page_ids(books, held, isolated, base)
    rev_rows, pen_rows = collect_proof(base) if base else ([], [])
    snapshot = inventory_snapshot(books, pages, held_page_ids=held, isolated_page_ids=isolated)
    coverage = page_coverage(pages, held, isolated)
    blocks = usable_blocks(pages, books, held, isolated)
    candidates = extract_candidates(blocks)
    all_candidates = [r for rows in candidates.values() for r in rows]
    drills = drills or {}
    decisions = [verify_candidate(c, drill=drills.get(str(c.get("id")))) for c in all_candidates]
    by_id = {str(c.get("id")): c for c in all_candidates}
    verified = [d for d in decisions if d["decision"] == "verified"]
    book_map = pdf_book_map(books, base) if base else {}
    index = proof_index(rev_rows, pen_rows, book_map=book_map)
    pm = proof_matches(index, block_match_keys(blocks))

    out_dir = out_root / batch
    out_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict] = {}
    files["sources.jsonl"] = write_jsonl_atomic(out_dir / "sources.jsonl", [
        {"source_id": b["source_id"], "root_id": b["root_id"], "sha256": b["sha256"], "pages": b["page_count"], "contiguous": b["contiguous"]}
        for b in books
    ])
    files["coverage.jsonl"] = write_jsonl_atomic(out_dir / "coverage.jsonl", coverage)
    files["candidates.jsonl"] = write_jsonl_atomic(out_dir / "candidates.jsonl", all_candidates)
    files["verified.jsonl"] = write_jsonl_atomic(out_dir / "verified.jsonl", decisions)
    # evidence 只按 capability_id 关联；review_status=verified 才计入覆盖（S82）。
    files["evidence.jsonl"] = write_jsonl_atomic(out_dir / "evidence.jsonl", [
        {
            "capability_id": d["id"],
            "source_id": d["source_id"],
            "source_sha256": next((b["sha256"] for b in books if b["source_id"] == d["source_id"]), ""),
            "locator": {"page": d["page_no"], "block_id": d["block_id"], "page_id": d["page_id"]},
            "review_status": "verified" if d["decision"] == "verified" else "pending",
        }
        for d in decisions if d["decision"] in ("verified", "reference")
    ])
    needs = [d for d in decisions if d["decision"] in ("needs_review", "rejected")]
    files["needs-review.jsonl"] = write_jsonl_atomic(out_dir / "needs-review.jsonl", needs)

    bundle = build_bundle(verified, by_id)
    bundle_dir = out_dir / ".cangjie" / "capabilities"
    (bundle_dir / "cards").mkdir(parents=True, exist_ok=True)
    try:
        import yaml  # type: ignore
    except ImportError:  # 无依赖回退：Bundle 结构简单，手写确定性 YAML
        yaml = None  # type: ignore
    bundle_path = bundle_dir / "verified.yaml"
    tmp = bundle_path.with_name("verified.yaml.tmp")
    if yaml is not None:
        text = yaml.safe_dump(bundle, allow_unicode=True, sort_keys=False)
    else:
        def _yq(v):
            s = str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
            return f'"{s}"'
        _lines = [
            "schema_version: 1",
            f"bundle_id: {_yq(bundle['bundle_id'])}",
            "book:",
            f"  title: {_yq(bundle['book']['title'])}",
            f"  source_pack: {_yq(bundle['book']['source_pack'])}",
            f"  baseline_tag: {_yq(bundle['book']['baseline_tag'])}",
            "entry:",
            f"  name: {_yq(bundle['entry']['name'])}",
            f"  description: {_yq(bundle['entry']['description'])}",
            "  core_principles:",
        ]
        for item in bundle["entry"]["core_principles"]:
            _lines.append(f"    - {_yq(item)}")
        _lines += ["  out_of_scope:"]
        for item in bundle["entry"]["out_of_scope"]:
            _lines.append(f"    - {_yq(item)}")
        _lines += ["  stop_conditions:"]
        for item in bundle["entry"]["stop_conditions"]:
            _lines.append(f"    - {_yq(item)}")
        _lines += [
            "router_entry:",
            f"  name: {_yq(bundle['router_entry']['name'])}",
            f"  description: {_yq(bundle['router_entry']['description'])}",
            f"promotion_budget: {bundle['promotion_budget']}",
            "capabilities: []" if not bundle["capabilities"] else "capabilities:",
        ]
        for cap in bundle["capabilities"]:
            _lines += [
                f"  - capability_id: {_yq(cap['capability_id'])}",
                f"    revision: {cap['revision']}",
                f"    status: {_yq(cap['status'])}",
                f"    slug: {_yq(cap['slug'])}",
                f"    title: {_yq(cap['title'])}",
                f"    importance: {_yq(cap['importance'])}",
                f"    importance_rationale: {_yq(cap['importance_rationale'])}",
                f"    one_liner: {_yq(cap['one_liner'])}",
                "    intents:",
            ]
            for item in cap["intents"]:
                _lines.append(f"      - {_yq(item)}")
            _lines.append("    keywords:")
            for item in cap["keywords"]:
                _lines.append(f"      - {_yq(item)}")
            _lines += [
                "    also_read: []",
                f"    card: {_yq(cap['card'])}",
                "    resources: []",
                "    frontmatter:",
                f"      description: {_yq(cap['frontmatter']['description'])}",
                "      tags:",
            ]
            for item in cap["frontmatter"]["tags"]:
                _lines.append(f"        - {_yq(item)}")
            _lines.append("    source_evidence:")
            for ev in cap["source_evidence"]:
                _lines.append(f"      - source_id: {_yq(ev['source_id'])}")
                _lines.append(f"        location: {_yq(ev['location'])}")
            _lines.append("    promotion:")
            _lines.append(f"      destination: {_yq(cap['promotion']['destination'])}")
        text = "\n".join(_lines) + "\n"
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, bundle_path)
    for cap in bundle["capabilities"]:
        cand = by_id.get(str(next((v["id"] for v in verified if v["id"] and cap["capability_id"].endswith(cap["slug"])), "")))
        card_text = render_card(cand or {}, next((v for v in verified if str(v.get("id")) == str((cand or {}).get("id"))), {})) if cand else "# 待核\n"
        card_path = bundle_dir / cap["card"]
        card_path.parent.mkdir(parents=True, exist_ok=True)
        card_path.write_text(card_text, encoding="utf-8", newline="\n")
    (bundle_dir / "destinations.json").write_text(json.dumps({"capabilities": [
        {"capability_id": c["capability_id"], "destination": c["promotion"]["destination"]} for c in bundle["capabilities"]
    ]}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (bundle_dir / "book").mkdir(parents=True, exist_ok=True)
    (bundle_dir / "book" / "overview.md").write_text(
        "# BOOK_OVERVIEW（B组，私有）\n\n18,822 页位中可用页按 coverage 状态汇总，见同批 coverage.jsonl 与 BOOK_OVERVIEW_ROWS.json。\n",
        encoding="utf-8",
    )
    _glossary_text = "# GLOSSARY（B组）\n\n" + "\n".join(
        f"- {r.get('term')}: {str(r.get('summary') or '')[:120]}" for r in candidates.get("glossary", [])[:200]
    ) + "\n"
    (bundle_dir / "book" / "glossary.md").write_text(_glossary_text, encoding="utf-8")

    ov = overview_rows(books, coverage, candidates)
    files["overview.json"] = _atomic_json(out_dir / "BOOK_OVERVIEW_ROWS.json", ov)
    pipeline_text = (
        "# PIPELINE_STATE（B组）\n\n"
        f"- version: {VERSION}\n- batch: {batch}\n"
        f"- books: {snapshot['books']} pages: {snapshot['pages']} reconciled: {snapshot['reconciled']}\n"
        f"- candidates: {len(all_candidates)} verified: {len(verified)} needs_review: {sum(1 for d in decisions if d['decision']=='needs_review')}\n"
        f"- proof: revision={index['revision_count']} pending={index['pending_count']} matched={pm}\n"
        "- stage: bundle_built_local（私有）\n"
    )
    files["PIPELINE_STATE.md"] = _atomic_md(out_dir / "PIPELINE_STATE.md", pipeline_text)
    files["GLOSSARY.md"] = _atomic_md(out_dir / "GLOSSARY.md", _glossary_text)
    files["references.md"] = _atomic_md(out_dir / "references.md", "# references（B组）\n\n参考候选见 verified.jsonl 中 decision=reference 行。\n")
    files["needs-review.md"] = _atomic_md(out_dir / "needs-review.md", "# needs-review（B组）\n\n" + "\n".join(f"- {d['id']} [{d['decision']}] {';'.join(d['reasons'])}" for d in needs[:500]) + "\n")

    manifest = {
        "version": VERSION,
        "batch": batch,
        "status": "published_local",
        "snapshot": snapshot,
        "decision_counts": dict(Counter(d["decision"] for d in decisions)),
        "candidate_counts": {k: len(v) for k, v in candidates.items()},
        "proof": {"revision": index["revision_count"], "pending": index["pending_count"], "matched": pm},
        "files": files,
        "bundle_capabilities": len(bundle["capabilities"]),
        "gaps": snapshot["gaps"] + (["no_verified_candidates"] if not verified else []),
    }
    manifest["manifest_sha256"] = sha256_obj({k: v for k, v in manifest.items() if k != "manifest_sha256"})
    files["manifest.json"] = _atomic_json(out_dir / "manifest.json", manifest)
    manifest["files"] = files
    return {
        "batch": batch,
        "status": manifest["status"],
        "books": snapshot["books"],
        "pages": snapshot["pages"],
        "reconciled": snapshot["reconciled"],
        "gaps": manifest["gaps"],
        "candidate_counts": manifest["candidate_counts"],
        "decision_counts": manifest["decision_counts"],
        "proof": manifest["proof"],
        "bundle_capabilities": manifest["bundle_capabilities"],
        "files": {k: v.get("rows", v.get("bytes")) for k, v in files.items()},
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--batch", default="b-books-001")
    parser.add_argument("--markdown-root", type=Path, default=None)
    parser.add_argument("--out-root", type=Path, default=None)
    parser.add_argument("--base", type=Path, default=None, help="私有基础目录(held/s38/b2-proof),默认 LOCALAPPDATA 下 TenderBlueprint")
    parser.add_argument("--limit-books", type=int, default=None)
    parser.add_argument("--drills", type=Path, default=None, help="逐候选演练JSONL路径(可选;S82禁止总开关)")
    args = parser.parse_args(argv)
    local = os.environ.get("LOCALAPPDATA")
    base = args.base or ((Path(local) if local else Path.home()) / "TenderBlueprint")
    drills = None
    if args.drills is not None:
        drills = {str(r.get("capability_id") or r.get("id")): r for r in _load_jsonl(args.drills) if isinstance(r, dict)}
    result = run_pipeline(
        markdown_root=args.markdown_root or _default_books_root(),
        out_root=args.out_root or _default_out_root(),
        batch=args.batch,
        base=base,
        drills=drills,
        limit_books=args.limit_books,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
