import sqlite3
import json
from types import SimpleNamespace

import pytest

from scripts import book_batch as batch


def test_order_and_holdout():
    rows = [{"root_id": root,"status":"ocr_pending","page_id":root+str(i)}
            for root in "AB" for i in range(3)]
    assert [r["page_id"] for r in batch.schedule(rows, {"A2"})] == [
        "A0","B0","A1","B1","B2","A2"]


def test_recovery(tmp_path, monkeypatch):
    psutil = pytest.importorskip("psutil")
    pytest.importorskip("pypdfium2")
    pytest.importorskip("PIL")
    monkeypatch.setattr(psutil,"virtual_memory",lambda:SimpleNamespace(available=10**11))
    monkeypatch.setattr(batch.shutil,"disk_usage",lambda p:SimpleNamespace(free=10**11))
    path=tmp_path/"synthetic"
    path.write_bytes(b"dummy")
    jobs=[dict(page_id=str(i),page_no=i,rotation=0,source_id="s",root_id="r",flags=[]) for i in range(1,4)]
    files={"s":(path,path.stat().st_mtime_ns,"abc")}
    monkeypatch.setattr(batch,"inventory",lambda root:(jobs,files,set()))
    monkeypatch.setattr(batch,"digest",lambda:"digest")
    calls=[]
    def fake(path,page):
        calls.append(page)
        if page==2 and calls.count(2)==1:
            raise TimeoutError
        return {"response":"施工工序交接记录文字","done_reason":"stop"},(300,400),1
    monkeypatch.setattr(batch,"recognize",fake)
    run=lambda **kwargs:batch.run(tmp_path,tmp_path,**kwargs)
    run(limit=1)
    run(limit=0)
    run(limit=0,retry_failed=True)
    assert calls==[1,2,3,2]
    assert batch.read(tmp_path/"status.json")["processed"]==3
    with sqlite3.connect(tmp_path/"queue.sqlite") as db:
        assert db.execute("select count(*) from attempts").fetchone()==(1,)
        db.execute("update pages set record='bad' where id='2'")
    with pytest.raises(ValueError,match="损坏"):
        run(limit=0)
    monkeypatch.setattr(batch,"digest",lambda:"changed")
    with pytest.raises(ValueError,match="配置变化"):
        run(limit=0)


def test_repeat_limit_is_page_local(monkeypatch, tmp_path):
    import io
    from urllib.error import HTTPError
    pdf = pytest.importorskip("pypdfium2")
    pytest.importorskip("PIL")
    path = tmp_path / "sample.pdf"
    with pdf.PdfDocument.new() as doc:
        doc.new_page(300, 400)
        doc.save(path)

    def fail(*args):
        raise HTTPError("local", 500, "error", {}, io.BytesIO(msg))

    monkeypatch.setattr(batch, "api", fail)
    msg = b'{"error":"prediction aborted, token repeat limit reached"}'
    result, size, attempts = batch.recognize(path, 1)
    assert result["done_reason"] == "token_repeat_limit"
    assert not result["response"] and attempts == 1
    msg = b'{"error":"out of memory"}'
    with pytest.raises(HTTPError):
        batch.recognize(path, 1)


def _inventory_fixture(statuses):
    from tenderblueprint.distill.book_contracts import page_id
    source, total = "dst-test", len(statuses)
    book = {"source_id": source, "page_count": total, "sha256": "b" * 64, "root_id": "r"}
    pages = [
        {"page_id": page_id(source, no), "source_id": source, "page_no": no,
         "root_id": "r", "status": status}
        for no, status in enumerate(statuses, 1)
    ]
    return {"books": [book], "pages": pages}


def test_held_pages_may_be_native_text():
    data = _inventory_fixture(["ocr_pending", "native_ok"])
    held = {"dst-test#p2"}
    jobs = batch.validate_inventory(data, held, expected=(1, 2, 1, 1))
    assert [j["page_id"] for j in jobs] == ["dst-test#p1"]


def test_held_page_must_exist_in_inventory():
    data = _inventory_fixture(["ocr_pending", "native_ok"])
    with pytest.raises(ValueError, match="留验页不在清册"):
        batch.validate_inventory(data, {"dst-test#p9"}, expected=(1, 2, 1, 1))

