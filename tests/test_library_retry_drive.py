"""S68 重识别驱动合成测试：假渲染/假识别，不读真实资料、不调模型。"""
import json
import sqlite3
from pathlib import Path

import pytest

from scripts import book_regions as regions
from scripts import library_retry_drive as drive


class _FakeImage:
    def __init__(self, size):
        self.size = size

    def crop(self, box):
        return _FakeImage((box[2] - box[0], box[3] - box[1]))

    def save(self, buf, format=None):  # noqa: A002 - 镜像 PIL 接口
        buf.write(b"fake-png")


def _setup_db(tmp_path: Path) -> sqlite3.Connection:
    db_path = tmp_path / "regions.sqlite"
    conn = regions.open_regions_db(db_path)
    conn.execute(
        "INSERT INTO pages(page_id, root_id, source_id, page_no, status, outcome,"
        " rotation, width, height, issues, categories, problem_type, old_retry_boxes,"
        " regions, notes, in_trial, trial_rank, original_record, original_checksum)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "dst-t#p1", "b01", "dst-t", 1, "planned", "pending_review", 0, 800, 1000,
            json.dumps(["repeat_blocks"]), json.dumps([]), "repeat",
            json.dumps([]),
            json.dumps([{
                "id": "dst-t#p1#region-01", "kind": "body", "box": [0, 0, 800, 500],
                "reading_order": 1, "source": "test", "pending": False,
            }, {
                "id": "dst-t#p1#region-02", "kind": "caption_pending", "box": None,
                "reading_order": 2, "source": "test", "pending": True,
            }]),
            json.dumps([]), 1, 1, "{}", "x",
        ),
    )
    conn.commit()
    return conn


def test_attempt_page_skips_pending_and_records(tmp_path: Path, monkeypatch):
    conn = _setup_db(tmp_path)
    fake_pdf = tmp_path / " ${tmp_path.name}.pdf"
    fake_pdf.write_bytes(b"%PDF-fake")
    monkeypatch.setattr(regions, "render_page_image", lambda p, n: _FakeImage((800, 1000)))
    calls = {"n": 0}

    def fake_recognize(png, _record):
        calls["n"] += 1
        return {"response": "正常合成文本", "done_reason": "stop"}, None, 1

    page_record = {"page_id": "dst-t#p1", "page_no": 1}
    page_plan = {"size": [800, 1000], "regions": json.loads(
        conn.execute("SELECT regions FROM pages WHERE page_id='dst-t#p1'").fetchone()[0])}
    summary = drive.attempt_page(
        conn=conn, pdf_path=fake_pdf, page_record=page_record,
        page_plan=page_plan, round_no=1, recognize_fn=fake_recognize,
    )
    assert summary["status"] == "attempted"
    assert summary["done"] == 1
    assert summary["pending_skipped"] == 1
    assert calls["n"] == 1
    outcome = conn.execute("SELECT outcome FROM pages WHERE page_id='dst-t#p1'").fetchone()[0]
    assert outcome == "repaired"
    conn.close()


def test_attempt_page_size_mismatch_no_recognize(tmp_path: Path, monkeypatch):
    conn = _setup_db(tmp_path)
    monkeypatch.setattr(regions, "render_page_image", lambda p, n: _FakeImage((640, 480)))

    def boom(*a, **k):  # pragma: no cover - 不应被调用
        raise AssertionError("尺寸不一致不应识别")

    summary = drive.attempt_page(
        conn=conn, pdf_path=tmp_path / "x.pdf",
        page_record={"page_id": "dst-t#p1", "page_no": 1},
        page_plan={"size": [800, 1000], "regions": []},
        round_no=1, recognize_fn=boom,
    )
    assert summary["status"] == "invalid_size"
    conn.close()


def test_dry_run_counts_held_filter(tmp_path: Path):
    base = tmp_path
    s51 = base / "book-workspace" / "s51"
    s51.mkdir(parents=True)
    plan = {
        "trial_page_ids": [f"dst-t#p{i}" for i in range(1, 6)],
        "pages": [{"page_id": f"dst-t#p{i}"} for i in range(1, 6)],
    }
    (s51 / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    distill = base / "distill-six" / "ocr"
    distill.mkdir(parents=True)
    (distill / "held.json").write_text(
        json.dumps({"jobs": [{"page_id": "dst-t#p2"}]}), encoding="utf-8"
    )
    assert drive.load_plan_pages(s51 / "plan.json")["trial_ids"] == plan["trial_page_ids"]
    held = drive.load_held_set(base)
    assert held == {"dst-t#p2"}
    kept = [p for p in plan["trial_page_ids"] if p not in held]
    assert len(kept) == 4
