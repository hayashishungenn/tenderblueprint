"""S82 逐条复核程序合成测试：未就绪阻塞、模板降级、完整通过。"""
import json
from pathlib import Path

from scripts.cj_books_review import api_probe, api_url, check_readiness, review_rows


def _batch(tmp_path: Path, rows, drills):
    d = tmp_path / "b-books-x"
    d.mkdir(parents=True)
    (d / "verified.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    (d / "drills.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in drills) + "\n", encoding="utf-8"
    )
    return d


def _row(cid="f001-s82", topic="scaffold"):
    return {
        "id": cid, "decision": "verified", "type": "framework", "topic": topic,
        "source_id": "dst-syn", "page_id": "dst-syn#p1", "page_no": 1,
        "block_id": "dst-syn#p1#b01", "V1_source_sufficiency": True,
    }


def test_readiness_blocked_without_runtime_or_pilot(tmp_path: Path):
    root = tmp_path / "distill"
    root.mkdir()
    ready = check_readiness(root)
    assert ready["ready"] is False
    assert "runtime_not_ready" in ready["blockers"]
    # B先行:不等待对方释放文件,故不再出现 pilot_release_absent 死锁项
    assert "pilot_release_absent" not in ready["blockers"]


def test_readiness_ready_when_both_present(tmp_path: Path):
    root = tmp_path / "distill"
    root.mkdir()
    (root / "runtime-r1929.json").write_text(
        json.dumps({
            "ready": True, "gpu": "合成GPU", "order": "B先A后",
            "base_url": "http://127.0.0.1:11439", "api": "/v1/chat/completions",
        }), encoding="utf-8"
    )
    ready = check_readiness(root)
    assert ready["ready"] is True
    assert ready["blockers"] == []


def test_api_url_joins_base_and_path():
    runtime = {"base_url": "http://127.0.0.1:11439/", "api": "/v1/chat/completions"}
    assert api_url(runtime) == "http://127.0.0.1:11439/v1/chat/completions"
    assert api_url({}) == ""
    assert api_probe({})["reason"] == "api_url_missing"
    assert api_probe("http://example.com/v1/chat/completions")["reason"] == "non_loopback_refused"


def test_template_drill_downgraded(tmp_path: Path):
    drill = {
        "candidate_id": "f001-s82", "topic": "scaffold",
        "input": "脚手架新输入", "expected": "输出:适用条件、步骤、检查项、待核清单(与上下文一致)",
        "observed": "输出:适用条件、步骤、检查项、待核清单(与上下文一致)",
        "benefit": "减少遗漏", "baseline": "无卡片凭经验",
        "reviewer": "合成复核人", "reviewed_at": "2026-12-15T00:00:00+08:00",
        "source_support": {"source_id": "dst-syn", "block_id": "dst-syn#p1#b01"},
    }
    d = _batch(tmp_path, [_row()], [drill])
    out = review_rows(d)
    assert out["counts"]["downgraded"] == 1
    assert out["rows"][0]["reason"] == "drill_template_reused"


def test_complete_drill_confirmed(tmp_path: Path):
    drill = {
        "candidate_id": "f001-s82", "topic": "scaffold",
        "input": "脚手架新输入:扣件式双排架高度20米",
        "expected": "逐项输出步距、连墙件与检查项",
        "observed": "逐项输出步距、连墙件与检查项",
        "benefit": "减少漏检统一口径", "baseline": "无卡片凭经验易漏连墙件",
        "plan": {"call_id": "plan-01", "response_hash": "780917e99fea6b51", "response_text": "plan-text", "actor": "planner"},
        "execution": {"call_id": "exec-01", "response_hash": "47f4a745dde721cd", "response_text": "exec-text", "actor": "executor"},
        "baseline_call": {"call_id": "base-01", "response_hash": "63110a632c1cbea4", "response_text": "base-text", "actor": "baseline"},
        "judge": {"call_id": "judge-01", "match": "yes", "response_hash": "8d51b287e41a867b", "response_text": "judge-text", "actor": "judge"},
        "reviewer": "合成复核人", "reviewed_at": "2026-12-15T00:00:00+08:00",
        "source_support": {"source_id": "dst-syn", "block_id": "dst-syn#p1#b01"},
    }
    d = _batch(tmp_path, [_row()], [drill])
    out = review_rows(d)
    assert out["counts"]["confirmed"] == 1
    assert out["rows"][0]["verdict"] == "confirmed"
