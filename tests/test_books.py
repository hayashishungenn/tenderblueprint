import hashlib
import json
from contextlib import closing

import pytest

from tenderblueprint.cli import main
from tenderblueprint.reflib import books


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("TENDERBLUEPRINT_BOOK_HOME", str(tmp_path / "index"))
    monkeypatch.setenv("TENDERBLUEPRINT_CAD_OFFLINE", "1")
    source = tmp_path / "source"
    source.mkdir()
    path = source / "暖通空调.md"
    path.write_bytes(("<!-- PDF 3-6 -->\r\n# 试验\r\n## 消防联动\r\n"
                      '管道\x00试压，风管安装 "OR" 100%\r\n<!-- PDF 7 -->\r\n调试').encode())
    manifest = tmp_path / "books.json"
    manifest.write_text(json.dumps([dict(book_id="001", source_pdf_rel="暖通空调.pdf",
                                        total_pages="7", pdf_sha256="a"*64)]), encoding="utf8")
    return path, manifest


def test_roundtrip(library, capsys):
    path, manifest = library
    def run(*args, status=0):
        assert main(["books", *args, "--json"]) == status
        return json.loads(capsys.readouterr().out)

    assert not run("list", status=1)["ok"]
    assert run("index", "--source", str(path.parent), "--manifest", str(manifest))["books"] == 1
    assert run("list", "--discipline", "暖通空调")["count"] == 1
    assert run("list", "--discipline", "GEO")["count"] == 0
    hit, = run("search", "风管安装", "--discipline", "FIRE")["hits"]
    assert hit["id"] == "001" and hit["pdf_range"] == [3, 6]
    assert hit["heading"] == "试验 / 消防联动" and hit["line"] == 4
    assert hit["nul_count"] == 1 and hit["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    raw = run("show", hit["id"], str(hit["line"]), "--context", "0")
    assert raw["text"][hit["column"]-1:].startswith("风管安装")
    assert run("search", "调试")["hits"][0]["pdf_range"] == [7, 7]
    assert run("search", '"OR"')["hits"]
    assert not run("search", "无命中")["hits"]
    assert not run("search", "风管安装", "--book", "002")["hits"]
    assert not run("show", "001", "999", status=1)["ok"]
    path.write_text("已更新", encoding="utf8")
    assert not run("search", "风管安装", status=1)["ok"]
    assert not run("show", "001", "4", status=1)["ok"]


def test_boundaries(library):
    path, _ = library
    path.write_text("甲"*(books.SIZE-1)+"乙丙丁戊\n"+"索引"*200, encoding="utf8")
    books.index_books(path.parent)
    with closing(books.open_index(books.database())) as db:
        hit, = books.search(db, "乙丙丁戊")["hits"]
        assert hit["column"] == books.SIZE and hit["pdf_range"] is None
        assert len(books.search(db, "丙丁戊")["hits"]) == 1
        assert books.search(db, "丁戊\n索引")["hits"]
        for query in [" ", "a"*97, "\0"]:
            with pytest.raises(ValueError):
                books.search(db, query)


def test_rebuild_protects_index(library, monkeypatch):
    path, manifest = library
    books.index_books(path.parent, manifest)
    original = books.database().read_bytes()
    extra = path.with_name("遗漏.md")
    extra.write_text("新书", encoding="utf8")
    with pytest.raises(ValueError):
        books.index_books(path.parent, manifest)
    extra.write_text("", encoding="utf8")
    with pytest.raises(ValueError):
        books.index_books(path.parent)
    assert original == books.database().read_bytes()
    monkeypatch.setenv("TENDERBLUEPRINT_BOOK_HOME", str(path.parent))
    with pytest.raises(ValueError):
        books.index_books(path.parent)
    assert not books.database().exists()
