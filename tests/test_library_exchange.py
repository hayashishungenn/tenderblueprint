"""S68 批次交换层合成测试：不读真实资料，全部用内存与临时目录。"""
import json
from pathlib import Path

import pytest

from tenderblueprint.distill.library_exchange import (
    LibraryExchangeError,
    dedupe_rows,
    mutually_exclusive_counts,
    publish_batch,
    read_jsonl,
    validate_card,
    validate_source,
    verify_batch,
)

SHA = "a" * 64
SHA2 = "b" * 64


def _source(page_id="dst-x#p1", status="ready"):
    return {
        "root_id": "b01",
        "source_id": "dst-x",
        "sha256": SHA,
        "locator": {"page_id": page_id, "page": 1},
        "status": status,
        "reason": "" if status != "blocked" else "held_out",
    }


def _card(card_id="card-1", page_id="dst-x#p1", status="draft"):
    return {
        "card_id": card_id,
        "topic": "合成主题",
        "discipline": "building",
        "applicability": ["合成适用"],
        "exclusions": [],
        "steps": ["合成步骤"],
        "checks": ["合成检查"],
        "parameters": [
            {"value": None, "unit": "mm", "condition": "合成条件", "status": "pending"}
        ],
        "evidence": [
            {
                "root_id": "b01",
                "source_id": "dst-x",
                "sha256": SHA,
                "locator": {"page_id": page_id, "page": 1},
            }
        ],
        "review_status": status,
    }


def test_validate_source_ok_and_bad_hash():
    validate_source(_source())
    bad = _source()
    bad["sha256"] = "not-a-hash"
    with pytest.raises(LibraryExchangeError):
        validate_source(bad)


def test_validate_card_requires_evidence_and_params():
    validate_card(_card())
    no_ev = _card()
    no_ev["evidence"] = []
    with pytest.raises(LibraryExchangeError):
        validate_card(no_ev)
    bad_param = _card()
    bad_param["parameters"] = [{"value": "", "unit": "mm", "condition": "c", "status": "verified"}]
    with pytest.raises(LibraryExchangeError):
        validate_card(bad_param)
    bad_status = _card(status="verified")
    with pytest.raises(LibraryExchangeError):
        validate_card(bad_status)


def test_dedupe_idempotent():
    rows = [_source(), _source(), _source(page_id="dst-x#p2")]
    result = dedupe_rows(rows, "sources")
    assert result["duplicates"] == 1
    assert len(result["rows"]) == 2
    cards = [_card(), _card()]
    assert dedupe_rows(cards, "cards")["duplicates"] == 1


def test_publish_and_verify_roundtrip(tmp_path: Path):
    out = tmp_path / "batch-1"
    manifest = publish_batch(
        out, "batch-1", [_source(), _source()], [_card()],
        gaps=["合成缺口"],
    )
    assert manifest["status"] == "published"
    assert manifest["files"]["sources.jsonl"]["rows"] == 1
    checked = verify_batch(out)
    assert checked["status"] == "verified"
    assert checked["files"]["cards.jsonl"]["rows"] == 1
    # 重复发布幂等：同输入二次发布行数不变。
    publish_batch(out, "batch-1", [_source()], [_card()])
    assert verify_batch(out)["files"]["sources.jsonl"]["rows"] == 1


def test_held_pages_blocked_not_deleted(tmp_path: Path):
    out = tmp_path / "batch-held"
    held = {"dst-x#p1"}
    publish_batch(out, "b-held", [_source(page_id="dst-x#p1")], [_card(page_id="dst-x#p1")],
                  held_page_ids=held)
    sources = read_jsonl(out / "sources.jsonl")
    cards = read_jsonl(out / "cards.jsonl")
    assert sources[0]["status"] == "blocked" and sources[0]["reason"] == "held_out"
    assert cards[0]["review_status"] == "blocked"


def test_verify_detects_tamper(tmp_path: Path):
    out = tmp_path / "batch-tamper"
    publish_batch(out, "b-t", [_source()], [_card()])
    path = out / "sources.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(LibraryExchangeError):
        verify_batch(out)


def test_mutually_exclusive_counts():
    assert mutually_exclusive_counts(["native_ok", "ocr_ok", "ocr_ok"], 3)["total"] == 3
    with pytest.raises(LibraryExchangeError):
        mutually_exclusive_counts(["native_ok"], 2)


def test_jsonl_roundtrip(tmp_path: Path):
    p = tmp_path / "x.jsonl"
    publish_batch(tmp_path / "b", "b-x", [_source()], [])
    assert json.loads((tmp_path / "b" / "manifest.json").read_text(encoding="utf-8"))["batch_id"] == "b-x"
    assert read_jsonl(tmp_path / "b" / "sources.jsonl")[0]["source_id"] == "dst-x"
    assert p.exists() is False
