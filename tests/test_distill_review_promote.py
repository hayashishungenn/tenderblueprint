"""S57.2 私有库审校晋级工具合成测试（脱敏，不读真实私有库）。

覆盖：只读清单、拒绝通配符自动审批、拒绝无审人/无理由晋级、
显式单条人工晋级写独立台账且不改原卡、撤销保留痕迹。
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import distill_review_promote as promote  # noqa: E402


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _card(title: str, *, fields: str = "甲字段、乙字段", refs: int = 1, avoid: str = "复核提醒文本") -> dict:
    return {
        "title": title,
        "topic": "测试专业",
        "when": "适用条件文本",
        "body": "正文方法文本",
        "fields": fields,
        "avoid": avoid,
        "refs": [{"group": "g", "id": f"r{i}", "source": "src", "locator": "p1"} for i in range(refs)],
        "status": "pending_review",
        "allow_auto_insert": False,
    }


def _write_workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    cards = [_card("合成卡甲"), _card("合成卡乙", refs=2)]
    (ws / "专项编制卡.json").write_text(
        json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return ws


def _card_id(title: str) -> str:
    return "draft-" + _digest(title)[:12]


def test_list_pending_readonly_and_counts(tmp_path):
    ws = _write_workspace(tmp_path)
    before = (ws / "专项编制卡.json").read_bytes()
    report = promote.list_pending(ws)
    assert report["read_only"] is True
    assert report["count"] == 2
    ids = {item["id"] for item in report["items"]}
    assert ids == {_card_id("合成卡甲"), _card_id("合成卡乙")}
    by_id = {item["id"]: item for item in report["items"]}
    assert by_id[_card_id("合成卡甲")]["source_count"] == 1
    assert by_id[_card_id("合成卡乙")]["source_count"] == 2
    assert by_id[_card_id("合成卡甲")]["pending_param_count"] == 2
    assert (ws / "专项编制卡.json").read_bytes() == before
    assert not (ws / "approved-registry.json").exists()


def test_list_pending_risk_hint_when_avoid_missing(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "专项编制卡.json").write_text(
        json.dumps([_card("合成卡丙", avoid="")], ensure_ascii=False), encoding="utf-8"
    )
    report = promote.list_pending(ws)
    assert report["items"][0]["has_risk_hint"] is True
    assert report["items"][0]["risk_hints"]


def test_reject_wildcard_and_missing_reviewer(tmp_path):
    ws = _write_workspace(tmp_path)
    import pytest

    with pytest.raises(ValueError, match="通配符"):
        promote.approve_ids(ws, ["*"], "审校人甲", "理由")
    with pytest.raises(ValueError, match="通配符"):
        promote.approve_ids(ws, ["all"], "审校人甲", "理由")
    with pytest.raises(ValueError, match="reviewer"):
        promote.approve_ids(ws, [_card_id("合成卡甲")], "", "理由")
    with pytest.raises(ValueError, match="note"):
        promote.approve_ids(ws, [_card_id("合成卡甲")], "审校人甲", "")
    with pytest.raises(ValueError, match="不存在"):
        promote.approve_ids(ws, ["draft-notexist"], "审校人甲", "理由")
    assert not (ws / "approved-registry.json").exists()


def test_explicit_single_approve_writes_registry_only(tmp_path):
    ws = _write_workspace(tmp_path)
    before = (ws / "专项编制卡.json").read_bytes()
    cid = _card_id("合成卡甲")
    result = promote.approve_ids(ws, [cid], "审校人甲", "已逐项核对出处与待核字段")
    assert result["approved"] == [cid]
    assert result["approved_count"] == 1
    registry = json.loads((ws / "approved-registry.json").read_text(encoding="utf-8"))
    assert len(registry["entries"]) == 1
    entry = registry["entries"][0]
    assert entry["id"] == cid
    assert entry["reviewer"] == "审校人甲"
    assert entry["revoked"] is False
    # 原卡不动：晋级只写独立台账
    assert (ws / "专项编制卡.json").read_bytes() == before
    # 重复晋级同一 id 不重复计数
    again = promote.approve_ids(ws, [cid], "审校人甲", "重复确认")
    assert again["approved"] == []
    assert again["skipped_already_approved"] == [cid]
    assert again["approved_count"] == 1


def test_revoke_keeps_trace_and_drops_count(tmp_path):
    ws = _write_workspace(tmp_path)
    cid = _card_id("合成卡乙")
    promote.approve_ids(ws, [cid], "审校人甲", "初审通过")
    result = promote.revoke_ids(ws, [cid], "审校人乙", "发现出处存疑，撤销")
    assert result["revoked"] == [cid]
    assert result["approved_count"] == 0
    registry = json.loads((ws / "approved-registry.json").read_text(encoding="utf-8"))
    entry = registry["entries"][0]
    assert entry["revoked"] is True
    assert entry["revoked_by"] == "审校人乙"


def test_cli_list_and_approve(tmp_path, capsys):
    ws = _write_workspace(tmp_path)
    assert promote.main(["--workspace", str(ws), "--list-pending"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["count"] == 2
    cid = _card_id("合成卡甲")
    assert promote.main([
        "--workspace", str(ws), "--approve-ids", cid,
        "--reviewer", "审校人甲", "--note", "CLI 显式晋级",
    ]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["approved"] == [cid]
    # CLI 通配符拒绝
    assert promote.main([
        "--workspace", str(ws), "--approve-ids", "*",
        "--reviewer", "审校人甲", "--note", "不应放行",
    ]) == 1
