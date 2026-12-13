"""四根书籍 OCR 隔离队列。依赖 pypdfium2、Pillow、psutil 和本机 Ollama。"""
import argparse
import base64
from collections import Counter, defaultdict, deque
from contextlib import closing
from hashlib import sha256, file_digest
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
import urllib.request
from urllib.error import HTTPError

from tenderblueprint.distill.batch_screen import flags, retry_boxes

MODEL = "AuditAid/PaddleOCR-VL-1.8-GGUF:latest"
URL = "http://127.0.0.1:11434/api/"
CONFIG = dict(model=MODEL, prompt="OCR:", stream=False,
              options=dict(num_predict=1600, temperature=0, repeat_penalty=1.05))


def read(path):
    return json.loads(path.read_bytes())


def api(route, data=None):
    req = urllib.request.Request(URL+route, None if data is None else json.dumps(data).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=240) as res:
        return json.load(res)


def digest():
    return next(m["digest"] for m in api("tags")["models"] if m["name"] == MODEL)


def schedule(rows, held):
    queues = defaultdict(deque)
    for r in rows:
        if r["status"] == "ocr_pending":
            queues[r["root_id"]].append(r)
    out = []
    while any(queues.values()):
        for key in sorted(queues):
            if queues[key]:
                out.append(queues[key].popleft())
    return sorted(out, key=lambda r: r["page_id"] in held)


def signature(obj):
    return sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def inventory(root):
    data = read(root/"book-workspace/s28/inventory.json")
    roots = {r["id"]: Path(r["path"]).resolve() for r in read(root/"reference-library-books.json")["roots"]}
    held = {j["page_id"] for j in read(root/"distill-six/ocr/held.json")["jobs"]}
    jobs = schedule(data["pages"], held)
    if (len(data["books"]), len(data["pages"]), len(jobs), len(held)) != (42, 18822, 13736, 16):
        raise ValueError("清册数量变化")
    if len({j["page_id"] for j in jobs}) != len(jobs):
        raise ValueError("页码重复")
    files = {}
    for book in data["books"]:
        base = roots[book["root_id"]]
        f = (base/book["rel_path"]).resolve()
        if not f.is_relative_to(base) or not f.is_file():
            raise ValueError("原件路径异常")
        stamp = f.stat().st_mtime_ns
        with f.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != book["sha256"]:
                raise ValueError("原件变化")
        files[book["source_id"]] = (f, stamp, book["sha256"])
    return jobs, files, held


def recognize(path, page):
    import pypdfium2 as pdf
    with pdf.PdfDocument(path) as doc:
        p = doc[page-1]
        img = p.render(scale=min(2.1, 1450/max(p.get_size()))).to_pil().convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    req = dict(CONFIG, images=[base64.b64encode(buf.getvalue()).decode()])
    for attempt in range(3):
        try:
            r = api("generate", req)
            if r.get("error") or not r.get("done"):
                raise RuntimeError("模型返回异常")
            return r, img.size, attempt+1
        except HTTPError as exc:
            if exc.code != 500 or b"token repeat limit reached" not in exc.read(4096):
                raise
            # Ollama 对重复生成主动中断。只隔离当前页，保留原图尺寸供分区复核。
            return {"response": "", "done_reason": "token_repeat_limit"}, img.size, attempt+1
        except TimeoutError:
            if attempt == 2:
                raise


def open_queue(db, config):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS meta(config TEXT);
    CREATE TABLE IF NOT EXISTS pages(id TEXT PRIMARY KEY,root TEXT,book TEXT,status TEXT,record TEXT,checksum TEXT);
    """)
    key = json.dumps(config, sort_keys=True)
    row = db.execute("SELECT config FROM meta").fetchone()
    if row and row[0] != key:
        raise ValueError("批次配置变化，请换新批次")
    if not row:
        db.execute("INSERT INTO meta VALUES (?)", (key,))
        db.commit()
    done = {}
    for pid, status, raw, check in db.execute("SELECT id,status,record,checksum FROM pages"):
        if signature([pid,status,raw]) != check:
            raise ValueError("损坏记录 "+pid)
        done[pid] = status
    return done


def run(root, out, limit, retry_failed=False):
    import psutil
    import pypdfium2 as pdf
    from PIL import __version__
    jobs, files, held = inventory(root)
    model = digest()
    cfg = dict(CONFIG, digest=model, renderer=str(pdf.V_PYPDFIUM2) if hasattr(pdf,"V_PYPDFIUM2") else str(pdf.version.PYPDFIUM_INFO),
               pillow=__version__, scale=2.1, longest=1450, region="full", rotation="pdf",
               inventory=signature([(j["page_id"], j["page_no"], j["root_id"], j["rotation"],
                                     files[j["source_id"]][2], j["page_id"] in held) for j in jobs]))
    with closing(sqlite3.connect(out/"queue.sqlite")) as db:
        done = open_queue(db, cfg)
        if retry_failed:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS attempts AS SELECT * FROM pages WHERE 0")
                db.execute("INSERT INTO attempts SELECT * FROM pages WHERE status='failed'")
                db.execute("DELETE FROM pages WHERE status='failed'")
            done = {k:v for k,v in done.items() if v!="failed"}
        errors = Counter()
        def report(state, active=None):
            counts = Counter(done.values())
            stats = dict(state=state, total=len(jobs), processed=len(done), counts=dict(counts),
                         active=active, remaining=len(jobs)-len(done)-int(bool(active)),
                         updated=time.time(), approved=0, auto_insert=False,
                         books={k:dict(Counter(done.get(j["page_id"],"pending") for j in jobs if j["source_id"]==k)) for k in files})
            tmp = out/"status.tmp"
            tmp.write_text(json.dumps(stats,ensure_ascii=False),encoding="utf8")
            tmp.replace(out/"status.json")
        report("ready")
        for j in jobs:
            pid = j["page_id"]
            if pid in done:
                continue
            if limit and len(done)>=limit:
                return report("pilot")
            if (out/"PAUSE").exists() or psutil.virtual_memory().available < 3*1024**3 or shutil.disk_usage(out).free < 5*1024**3:
                return report("paused")
            path,stamp,sha = files[j["source_id"]]
            if path.stat().st_mtime_ns != stamp or digest()!=model:
                return report("source_or_model_changed")
            report("running",pid)
            start=time.monotonic()
            record=dict(page=j["page_no"], label=j.get("printed_page"), rotation=j["rotation"],
                        file_sha256=sha, held=pid in held, hints=j["flags"], approved=False)
            key=j["root_id"]
            try:
                response,size,attempts=recognize(path,j["page_no"])
                issues=flags(response.get("response",""),response.get("done_reason",""))
                if response.get("done_reason") == "token_repeat_limit":
                    issues.append("token_repeat_limit")
                status="isolated" if issues else "review"
                record.update(response=response, size=size, issues=issues, attempts=attempts)
                if issues:
                    record["retry_boxes"]=retry_boxes(*size,columns=2 if "two_column" in j["flags"] else 1)
                errors[key]=0
            except Exception as exc:
                record["failure"]=type(exc).__name__
                status="failed"
                errors[key]+=1
                if isinstance(exc,MemoryError) or getattr(exc,"code",0)>=500:
                    errors[key]=3
            record["elapsed"]=round(time.monotonic()-start,3)
            raw=json.dumps(record,ensure_ascii=False)
            db.execute("INSERT INTO pages VALUES (?,?,?,?,?,?)",(pid,key,j["source_id"],status,raw,signature([pid,status,raw])))
            db.commit()
            done[pid]=status
            if errors[key]>=3:
                return report("service_error")
            if len(done)%100==0:
                report("checkpoint")
            time.sleep(.2)
        report("finished_with_failures" if "failed" in done.values() else "finished")


if __name__=="__main__":
    import msvcrt
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit",type=int,default=20)
    parser.add_argument("--retry-failed",action="store_true")
    args=parser.parse_args()
    base=Path(os.environ["LOCALAPPDATA"])/"TenderBlueprint"
    output=base/"book-workspace/s38"
    output.mkdir(exist_ok=True)
    with (output/"worker.lock").open("a+b") as lock:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        try:
            import psutil
            psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
            run(base,output,args.limit,args.retry_failed)
        except BaseException as e:
            status_file=output/"status.json"
            old=read(status_file) if status_file.exists() else {}
            old.update(state="stopped",active=None,error=type(e).__name__,updated=time.time())
            if "processed" in old:
                old["remaining"]=old["total"]-old["processed"]
            tmp=output/"status.tmp"
            tmp.write_text(json.dumps(old),encoding="utf8")
            tmp.replace(status_file)
            (output/"failure.txt").write_text(type(e).__name__,encoding="utf8")
            raise SystemExit(1)
