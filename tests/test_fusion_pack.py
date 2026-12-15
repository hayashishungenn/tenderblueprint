"""S71 离线重建与空库纯模板（合成内存卡，不读真实原件/根）。"""

from __future__ import annotations

import json

import pytest

from tenderblueprint.distill.fusion_batch import FusionError
from tenderblueprint.distill.fusion_pack import (
    empty_library_template,
    load_fusion_summary,
    rebuild_offline,
)


def _cards():
    hist = [{"card_id": "HIST-ROOF-01", "topic": "屋面防水", "discipline": "建筑",
             "applicability": ["屋面防水工程"], "steps": ["基层清理后铺贴卷材"],
             "evidence": [{"source_id": "dst-aaaa0001", "sha256": "0" * 64}],
             "review_status": "draft"}]
    books = [{"card_id": "BOOK-ROOF-01", "topic": "屋面防水", "discipline": "建筑",
              "applicability": ["屋面防水"], "steps": ["先做附加层再铺贴"],
              "evidence": [{"source_id": "dst-bbbb0002", "sha256": "1" * 64}],
              "review_status": "draft"}]
    return hist, books


def test_rebuild_offline_without_resolver_is_unverified():
    hist, books = _cards()
    out = rebuild_offline(hist, books)
    assert out["offline"] is True
    assert out["source_statuses"] == {"dst-aaaa0001": "unverified", "dst-bbbb0002": "unverified"}
    assert out["revoked_applied"] == []


def test_rebuild_offline_applies_revocations():
    hist, books = _cards()
    out = rebuild_offline(hist, books, revocations={"revocations": [{"source_id": "dst-aaaa0001"}]})
    assert out["revoked_applied"] == ["dst-aaaa0001"]
    assert out["source_statuses"]["dst-aaaa0001"] == "revoked"
    assert out["category_summary"]["units_with_history"] == 0


def test_rebuild_offline_resolver_changed_and_missing():
    hist, books = _cards()
    out = rebuild_offline(hist, books, resolver=lambda sid: "tampered" if sid == "dst-aaaa0001" else None)
    assert out["source_statuses"]["dst-aaaa0001"] == "changed"
    assert out["source_statuses"]["dst-bbbb0002"] == "missing"


def test_empty_library_template_reports_all_gaps():
    templ = empty_library_template()
    assert templ["available"] is False
    assert templ["reason"] == "empty_library"
    assert templ["category_report"]["summary"]["candidate_cards"] == 0
    assert templ["category_report"]["summary"]["planned_units"] == 42


def test_load_fusion_summary_missing_is_explicit(tmp_path):
    with pytest.raises(FusionError) as exc:
        load_fusion_summary(tmp_path)
    assert exc.value.code == "summary_missing"


def test_load_fusion_summary_reads_written_doc(tmp_path):
    (tmp_path / "fusion-summary.json").write_text(
        json.dumps({"freeze": {"holdout": 0}}), encoding="utf-8", newline="\n"
    )
    doc = load_fusion_summary(tmp_path)
    assert doc["freeze"]["holdout"] == 0
