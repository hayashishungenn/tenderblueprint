"""S34 模拟本机卡片、候选索引和双模式 S26 草稿。"""

import hashlib
import json
import re
import sqlite3
from contextlib import closing

import pytest

from tenderblueprint.distill.compose import compose_modules, plan_composition
from tenderblueprint.distill.modules import reusable_blockers
from tenderblueprint.distill.private_modules import build_modules


def _insert(db, body, topic):
    k = hashlib.sha256(re.sub(r"\s+", "", body).encode()).hexdigest()[:24]
    db.execute("INSERT OR IGNORE INTO material VALUES (?,?)", (k, body))
    db.execute("INSERT INTO ref VALUES (?,?,?,?,?,?)", (k, topic, "A", "opaque-id", "opaque-source", "p31"))


@pytest.fixture
def sample(tmp_path):
    db_path = tmp_path / "索引.sqlite"
    with closing(sqlite3.connect(db_path)) as db:
        db.executescript("""
            CREATE TABLE material(k TEXT PRIMARY KEY,body TEXT);
            CREATE TABLE ref(k TEXT,topic TEXT,origin TEXT,refid TEXT,source TEXT,loc TEXT);
        """)
        for topic in ("防水", "交接"):
            _insert(db, "旧版 9号楼的隐蔽记录。", topic)
        db.commit()
    card = {
        "title": "屋面防水·接口", "when": "存在隐蔽交接",
        "body": "分区记录交接结果。", "fields": "部位、记录编号",
        "avoid": "核对本次图纸。", "allow_auto_insert": False, "status": "pending_review",
        "refs": [{"group": "A", "id": "opaque-id", "source": "opaque-source", "locator": "p31"}],
    }
    return tmp_path / "cards.json", db_path, card


def _build(src, db, *cards):
    src.write_text(json.dumps(cards, ensure_ascii=False), encoding="utf-8")
    return build_modules(src, db)


def test_two_modes_and_pending_not_publishable(sample, tmp_path):
    src, db, card = sample
    before = db.read_bytes()
    modules, texts, provenance = _build(src, db, card)
    assert before == db.read_bytes()
    m = modules[0]
    mid = m["module_id"]
    assert m["draft_only"] and not m["allow_auto_insert"]
    assert any("origin=pending" in s for s in reusable_blockers(m, texts[mid]))
    assert provenance[0]["refs"][0]["source"] == "opaque-source"
    assert provenance[0]["refs"][0]["source_text_sha256"] == hashlib.sha256(
        "旧版 9号楼的隐蔽记录。".encode()
    ).hexdigest()
    req = {
        "mode": "both", "synthetic": True, "draft_workspace": True, "conditions": m["requires"],
        "requirements": [{"req_id": "R1", "text": "屋面防水", "module_ids": [mid]}],
        "parameters": {m["parameters"][0]["key"]: "南区"},
    }
    plan = plan_composition(req, modules, texts)
    assert [p["label"] for p in plan["pending"]] == ["记录编号"]
    assert not plan_composition({**req, "conditions": []}, modules, texts)["selected"]
    out = tmp_path / "draft"
    compose_modules(req, modules, texts, out)
    for mode in ("document", "visual"):
        rendered = "\n".join(f.read_text(encoding="utf-8") for f in (out / "source" / mode).rglob("*.typ"))
        for term in ("南区", "【待核：记录编号】", card["when"], card["body"], card["avoid"]):
            assert term in rendered
        assert not any(term in rendered for term in ("9号楼", "opaque-id", "opaque-source", "p31"))


def test_id_survives_reordering_without_parameter_crosstalk(sample):
    src, db, card = sample
    other = {**card, "title": "屋面防水·复验"}
    first = _build(src, db, card, other)[0]
    second = _build(src, db, other, card)[0]
    assert first == list(reversed(second))
    assert first[0]["parameters"][0]["key"] != first[1]["parameters"][0]["key"]


@pytest.mark.parametrize("key", ["id", "group", "source", "locator"])
def test_ref_mismatch(sample, key):
    src, db, card = sample
    card["refs"][0][key] += "-wrong"
    with pytest.raises(ValueError, match="定位"):
        _build(src, db, card)


@pytest.mark.parametrize("change", [
    {"allow_auto_insert": True}, {"status": "verified"}, {"refs": []},
    {"fields": "位置、位置"}, {"body": "参数{{old}}"}, {"title": "C:/private/file"},
])
def test_reject_invalid_cards(sample, change):
    src, db, card = sample
    with pytest.raises(ValueError):
        _build(src, db, {**card, **change})


def test_duplicate_title_and_duplicate_ref(sample):
    src, db, card = sample
    with pytest.raises(ValueError, match="标题重复"):
        _build(src, db, card, card)
    with pytest.raises(ValueError, match="引用重复"):
        _build(src, db, {**card, "refs": card["refs"] * 2})


@pytest.mark.parametrize("mode", ["missing", "modified", "ambiguous"])
def test_bad_material(sample, mode):
    src, db, card = sample
    with closing(sqlite3.connect(db)) as conn:
        if mode == "missing":
            conn.execute("DELETE FROM material")
        elif mode == "modified":
            conn.execute("UPDATE material SET body='摘要失效'")
        else:
            _insert(conn, "冲突来源内容", "交接")
        conn.commit()
    with pytest.raises(ValueError, match="正文"):
        _build(src, db, card)

def test_private_selection_preserves_requested_order():
    from scripts.private_drafts import select

    modules = [{"title": "甲"}, {"title": "乙"}]
    assert select(modules, ["乙", "甲"]) == modules[::-1]
    for names in (["甲", "甲"], ["缺项"]):
        with pytest.raises(ValueError):
            select(modules, names)


def test_private_batch_refuses_parent(tmp_path):
    from scripts.private_drafts import make_draft

    with pytest.raises(ValueError, match="新的目录"):
        make_draft(tmp_path, "../outside")


def test_private_typst_batch(sample):
    import shutil
    import subprocess
    from pypdf import PdfReader
    from scripts.private_drafts import make_draft

    if not shutil.which("typst"):
        pytest.skip("需要本机 Typst")
    fonts = subprocess.check_output(["typst", "fonts"]).decode("utf-8")
    if not any(f in fonts for f in ("SimSun", "Noto Serif SC", "Source Han Serif SC")) or not any(
        f in fonts for f in ("SimHei", "Noto Sans SC", "Source Han Sans")
    ):
        pytest.skip("需要文字型和图册型中文字体")
    src, db, card = sample
    root = src.parent
    db.rename(root / "施工素材.sqlite")
    cards = [dict(card, title=f"交接检查第{i}段") for i in range(11)]
    for i, item in enumerate(cards):
        item["body"] = f"第{i}段的分区交接记录。"
    (root / "专项编制卡.json").write_text(json.dumps(cards), encoding="utf-8")
    result = make_draft(root, "样稿")
    assert result["approved"] is False and result["pending"] == 22
    assert result["pages"]["visual"] == 24
    assert result["check_pages"] == 11
    dest = root / "样稿"
    doc = dest / "双模式/source/document/main.pdf"
    text = "".join(p.extract_text() for p in PdfReader(doc).pages)
    assert "opaque-source" not in text and "draft-" not in text
    assert "记录编号" in text and "待核" in text
    assert len(json.loads((dest / "内部来源.json").read_bytes())) == 11
    with pytest.raises(FileExistsError):
        make_draft(root, "样稿")


@pytest.mark.parametrize("key", ["steps", "checks", "figure", "exceptions"])
def test_draft_extra_field_privacy(sample, key):
    src, db, card = sample
    card[key] = "D:/private/example.png"
    with pytest.raises(ValueError, match="私有"):
        _build(src, db, card)
