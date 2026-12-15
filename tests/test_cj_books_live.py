"""r1929 驱动可复演测试：逐段落盘、哈希重算、断点跳过。"""
import hashlib
import json
from pathlib import Path

import scripts.cj_books_live as live


def test_run_one_saves_all_stages_and_resumes(tmp_path: Path, monkeypatch):
    calls = []

    def fake_call(endpoint, model, prompt):
        calls.append(prompt[:20])
        # 按提示词角色返回对应四段响应
        if "规划员" in prompt:
            text = json.dumps({"input": "脚手架新输入场景", "expected": "输出连墙件与步距检查要点", "points": ["连墙件", "步距"]}, ensure_ascii=False)
        elif "执行者" in prompt:
            text = json.dumps({"observed": "输出连墙件与步距检查要点"}, ensure_ascii=False)
        elif "无任何原文" in prompt:
            text = json.dumps({"baseline": "凭经验列项"}, ensure_ascii=False)
        else:
            text = json.dumps({"match": "yes", "benefit": "减少漏检"}, ensure_ascii=False)
        return text, hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    monkeypatch.setattr(live, "call_stage", fake_call)
    cand = {
        "id": "f001-live", "type": "framework", "title": "脚手架合成",
        "summary": "扣件式脚手架步骤", "source_id": "dst-syn", "page_id": "dst-syn#p1",
        "page_no": 1, "block_id": "dst-syn#p1#b01", "chapter": "合成章",
        "signals": {"procedure": True}, "missing_conditions": [],
    }
    item_dir = tmp_path / "scaffold" / "f001-live"
    record = live.run_one(cand, "脚手架原文片段", "scaffold", endpoint="http://127.0.0.1:9/x", model="m", item_dir=item_dir, epoch=7)
    assert record["verdict"] == "verified"
    assert record["epoch"] == 7 and record["owner"] == "B"
    assert record["replayable"] is True
    for stage in ("plan", "execution", "baseline", "judge"):
        assert (item_dir / stage / "request.txt").is_file()
        assert (item_dir / stage / "response.txt").is_file()
    # 断点恢复:已完成条不再打API
    calls.clear()
    again = live.run_one(cand, "脚手架原文片段", "scaffold", endpoint="http://127.0.0.1:9/x", model="m", item_dir=item_dir)
    assert again["verdict"] == "verified"
    assert calls == []
    # 越轮中止:owner/epoch 不符时不打API且已落盘段保留
    turn_path = tmp_path / "turn.json"
    turn_path.write_text(json.dumps({"owner": "A", "epoch": 2}), encoding="utf-8")
    calls.clear()
    try:
        live.run_one(
            cand, "脚手架原文片段", "scaffold",
            endpoint="http://127.0.0.1:9/x", model="m",
            item_dir=tmp_path / "scaffold" / "f002-live",
            force=True, turn_path=turn_path, owner="B", epoch=2,
        )
        raise AssertionError("应抛 TurnLostError")
    except live.TurnLostError:
        pass
    assert calls == []
