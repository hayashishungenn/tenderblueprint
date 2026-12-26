"""离线 Markdown 参考书。原文按字符偏移存储，展示前重新核对源文件。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from bisect import bisect_right
from collections import Counter
from contextlib import closing
from functools import lru_cache
from pathlib import Path

RULES = {
    "GEO": ("地基基础", "地基|桩基|基坑|岩土|土力学|土方|降水工程"),
    "STR": ("主体结构", "结构|钢筋|混凝土|砌体|抗震|材料力学|平法|G101"),
    "DECO": ("装饰装修", "装修|装饰|抹灰|改造"),
    "WATERPROOF": ("防水屋面", "防水|屋面"),
    "HVAC": ("暖通空调", "暖通|通风|空调|制冷|供热|采暖|冷库|风机|空气净化|热力学|锅炉"),
    "PLUMB": ("给排水", "给水|排水|水处理|水泵|给排水"),
    "ELEC": ("建筑电气", "电气|电力|电机|电路|变电|配电|电缆|照明|防雷|接地|供电|光伏|电工"),
    "AUTO": ("智能化与仪表", "智能|弱电|自动化|自控|仪表|过程控制|自动控制|通信|信号与系统|PLC|BACnet|西门子"),
    "FIRE": ("消防工程", "消防|灭火|消火栓|防排烟|火灾|防火"),
    "IND": ("工业设备与管道", "工业|动力管道|管道|法兰|阀门|压力容器|化工|天然气|压缩机|锅炉|制药|设备安装"),
    "CLEAN": ("洁净工程", "洁净|净化|GMP"),
    "BIM": ("BIM", "BIM|建筑信息模型"),
    "MGMT": ("施工管理与造价", "安全文明|质量|绿色施工|经理|总工|造价|施工组织|进度计划|白玉兰奖"),
    "MUNI": ("市政工程", "市政|城市道路|公路|桥梁"),
    "CD": ("人防工程", "人防|防空地下室"),
    "ELEV": ("电梯", "电梯"),
    "ENER": ("建筑节能", "节能|能源存储|保温"),
    "ROOM": ("机房工程", "数据中心|机房"),
    "BLDG": ("房建综合", "建筑设计|建筑施工|建筑产品|建筑设备|建筑声学|规划|土木工程|工程建设标准"),
    "IT": ("计算机技术", "Linux|深度学习|PyTorch"),
}
PATTERNS = {k: re.compile(v, re.I) for k, (_, v) in RULES.items()}
PAGE = re.compile(r"^<!--\s*PDF\s+(\d+)(?:\s*[-–—]\s*(\d+))?\s*-->\s*$", re.M)
HEADING = re.compile(r"^(#{1,6})[ \t]+([^\n]+)", re.M)
SIZE, MAX_QUERY = 1600, 96
APP_ID = 0x54424231


def categories(text):
    return [code for code, pattern in PATTERNS.items() if pattern.search(text)]


def classify(path):
    tags = categories(path.stem)
    if "电气" in path.parts and "IT" not in tags and "ELEC" not in tags:
        tags.append("ELEC")
    if not tags and "结构" in path.parts:
        tags.append("STR")
    return tags or ["OTHER"]


def database():
    base = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".local/share")
    return Path(os.getenv("TENDERBLUEPRINT_BOOK_HOME") or base / "TenderBlueprint/books") / "books.sqlite3"


def read_book(path):
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip("\0 \t\r\n"):
        raise ValueError("书稿为空或含非法字符")
    return text, hashlib.sha256(raw).hexdigest()


def catalog(source, manifest):
    paths = sorted(source.rglob("*"))
    docs = {}
    for p in paths:
        if p.is_symlink() or p.resolve() != p:
            raise ValueError("书库内存在链接，请使用独立的原文目录")
        if p.is_file() and p.suffix.lower() == ".md":
            docs[p.relative_to(source).as_posix()] = p
    if not docs:
        raise ValueError("目录中没有 Markdown 书稿")
    if not manifest:
        return [(hashlib.sha256(n.encode()).hexdigest()[:16], n, {}) for n in docs]
    result = []
    items = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(items, list):
        raise ValueError("书目须为 JSON 数组")
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("book_id"), (str, int)):
            raise ValueError("书号无效")
        if not re.fullmatch(r"[\w.-]+", str(item["book_id"])):
            raise ValueError("书号含有无效字符")
        pdf = item["source_pdf_rel"]
        name = Path(pdf).with_suffix(".md").as_posix()
        if name not in docs or Path(pdf).suffix.lower() != ".pdf":
            raise ValueError("书目与 Markdown 路径不一致或重复")
        docs.pop(name)
        meta = {"pdf": pdf, "pdf_sha256": item["pdf_sha256"], "pages": int(item["total_pages"])}
        if not re.fullmatch(r"[0-9a-fA-F]{64}", meta["pdf_sha256"]) or meta["pages"] < 1:
            raise ValueError("书目哈希或页数无效")
        result.append((str(item["book_id"]), name, meta))
    if docs:
        raise ValueError("存在未登记的 Markdown")
    return result


def headings(text):
    stack = {}
    for match in HEADING.finditer(text):
        level = len(match[1])
        stack = {k: v for k, v in stack.items() if k < level}
        stack[level] = match[2].strip()[:150]
        yield match.start(), " / ".join(stack.values())


def chunks(book, text, tags):
    # 边界向后覆盖最长查询，检索时按起点去掉重叠命中。
    marks = list(headings(text))
    starts = [pos for pos, _ in marks]
    for offset in range(0, len(text), SIZE):
        body = text[offset:offset + SIZE + MAX_QUERY - 1].replace("\0", "\ufffd")
        lo = bisect_right(starts, offset)
        hi = bisect_right(starts, offset + SIZE - 1)
        titles = " ".join(t for _, t in marks[max(0, lo - 1):hi])
        codes = sorted(set(tags + categories(titles)))
        yield book, offset, body, titles, "|" + "|".join(codes) + "|"


def open_index(path):
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    if conn.execute("PRAGMA application_id").fetchone()[0] != APP_ID:
        conn.close()
        raise ValueError("目标文件不是参考书索引")
    conn.row_factory = sqlite3.Row
    return conn


def index_books(source, manifest=None):
    source = source.resolve(strict=True)
    dest = database()
    if dest.resolve().is_relative_to(source) or dest.is_symlink():
        raise ValueError("索引须放在原文目录之外，且不得使用文件链接")
    records = catalog(source, manifest)
    if dest.exists():
        open_index(dest).close()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / dest.name
        with closing(sqlite3.connect(stage)) as db:
            db.executescript(f"""
                PRAGMA application_id={APP_ID};
                CREATE TABLE books(id TEXT PRIMARY KEY, path TEXT, meta TEXT);
                CREATE TABLE parts(book TEXT, pos INTEGER, body TEXT, titles TEXT, tags TEXT);
                CREATE VIRTUAL TABLE ft USING fts5(body, content='parts', tokenize='trigram');
            """)
            for book, rel, meta in records:
                path = source / rel
                text, sha = read_book(path)
                tags = classify(Path(rel))
                meta.update(id=book, title=path.stem, relative_path=rel, sha256=sha,
                            disciplines=tags, lines=text.count("\n") + 1, nul_count=text.count("\0"))
                db.execute("INSERT INTO books VALUES(?,?,?)", (book, str(path), json.dumps(meta, ensure_ascii=False)))
                db.executemany("INSERT INTO parts VALUES(?,?,?,?,?)", chunks(book, text, tags))
            db.execute("INSERT INTO ft(ft) VALUES('rebuild')")
            db.execute("INSERT INTO ft(ft,rank) VALUES('integrity-check',1)")
            db.commit()
            count = db.execute("SELECT count(*) FROM parts").fetchone()[0]
        os.replace(stage, dest)
    return {"books": len(records), "chunks": count, "index": str(dest)}


def resolve_code(name):
    if not name:
        return None
    for code, (label, _) in RULES.items():
        if name.upper() == code or name == label:
            return code
    if name.upper() == "OTHER":
        return "OTHER"
    raise ValueError("未知专业，请用 books list 查看专业代码")


def list_books(db, discipline=None):
    code = resolve_code(discipline)
    books = [json.loads(r[0]) for r in db.execute("SELECT meta FROM books ORDER BY id")]
    if code:
        books = [b for b in books if code in b["disciplines"]]
    counts = Counter(c for b in books for c in b["disciplines"])
    return {"count": len(books), "disciplines": {c: {"name": RULES.get(c, ("其他",))[0],
            "books": n} for c, n in counts.items()}, "books": books}


def source_text(db, book):
    row = db.execute("SELECT * FROM books WHERE id=?", (book,)).fetchone()
    if not row:
        raise ValueError("书号不存在")
    meta = json.loads(row["meta"])
    text, sha = read_book(Path(row["path"]))
    if sha != meta["sha256"]:
        raise ValueError(f"书号 {book} 的原文已更新，请重建索引")
    return meta, row["path"], text


def location(meta, path, text, pos):
    mark = next((m for m in reversed(list(PAGE.finditer(text))) if m.start() <= pos), None)
    pages = None
    if mark:
        first, last = int(mark[1]), int(mark[2] or mark[1])
        if 1 <= first <= last <= meta.get("pages", last):
            pages = [first, last]
    section = next((t for i, t in reversed(list(headings(text))) if i <= pos), "")
    line = text.count("\n", 0, pos) + 1
    return {**meta, "file": path, "line": line, "column": pos - text.rfind("\n", 0, pos),
            "heading": section, "pdf_range": pages, "status": "pending_review"}


def show(db, book, line, context):
    meta, path, text = source_text(db, book)
    if not 1 <= line <= meta["lines"] or not 0 <= context <= 30:
        raise ValueError("行号超出原文范围或上下文超过 30 行")
    lines = text.split("\n")
    start, end = max(1, line-context), min(len(lines), line+context)
    pos = sum(len(s)+1 for s in lines[:line-1])
    return {**location(meta, path, text, pos), "first_line": start, "last_line": end,
            "text": "\n".join(lines[start-1:end])}


def search(db, query, discipline=None, book=None, limit=10):
    if not query.strip() or len(query) > MAX_QUERY or any(c in query for c in ("\0", "\ufffd")) or not 1 <= limit <= 100:
        raise ValueError("查询须为 1–96 个字符，返回数量须为 1–100")
    code = resolve_code(discipline)
    sql = "SELECT p.*, instr(p.body,:q)-1 AS hit FROM parts p "
    params = {"q": query, "size": SIZE, "limit": limit, "book": book, "tag": f"|{code}|"}
    if len(query) >= 3:
        sql += "JOIN ft ON ft.rowid=p.rowid WHERE ft MATCH :phrase "
        params["phrase"] = '"' + query.replace('"', '""') + '"'
    else:
        sql += "WHERE 1 "
    if code:
        sql += "AND instr(p.tags,:tag)>0 "
    if book:
        sql += "AND p.book=:book "
    sql += "AND hit >= 0 AND hit < :size "
    sql += "ORDER BY (instr(p.titles,:q)>0) DESC, hit, p.book, p.pos LIMIT :limit"
    read = lru_cache(maxsize=3)(source_text)
    hits = []
    for row in db.execute(sql, params):
        meta, path, text = read(db, row["book"])
        pos = row["pos"] + row["hit"]
        if not text.startswith(query, pos):
            raise ValueError("索引与原文位置不一致，请重建索引")
        hits.append({**location(meta, path, text, pos), "tags": row["tags"].strip("|").split("|"),
                     "excerpt": text[max(0,pos-75):pos+len(query)+125]})
    return {"query": query, "hits": hits}
