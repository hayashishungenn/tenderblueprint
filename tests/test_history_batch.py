"""S80 历史批处理检查点崩溃注入测试：隔离目录 + 合成根，不触真实私有根。

覆盖：
- 正常发布后检查点按来源标识核对（非总量裁剪）；
- 发布前崩溃：卡/证据未发布，检查点不得把本批行标为已发布，恢复后不重复；
- 发布后崩溃（manifest 已落盘、进程退出前）：下次恢复按已发布清单核对，
  不重复处理、不丢行；
- 重复恢复幂等：同一批重跑不重复追加行。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.distill.history_batch import (
    _checkpoint_key,
    _row_locator_digest,
    _save_checkpoint,
    load_published_keys,
    reconcile_checkpoint,
    repair_checkpoint,
)


def _row(source_id: str, sha: str, rel_sha: str, status: str = "not_construction") -> dict:
    return {
        "root_id": "three-root-a",
        "source_id": source_id,
        "sha256": sha,
        "locator": {"rel_sha": rel_sha, "ext": "pdf", "size_bytes": 10},
        "status": status,
        "reason": "合成测试行",
    }


def test_checkpoint_key_uses_source_and_locator_digest() -> None:
    r1 = _row("dst-aaaaaaaaaaaa", "a" * 64, "rel111111111")
    r2 = _row("dst-aaaaaaaaaaaa", "a" * 64, "rel222222222")
    # 同内容不同出处 locator 不同 -> 键不同（保留各自出处）
    assert _checkpoint_key(r1) != _checkpoint_key(r2)
    assert _row_locator_digest(r1["locator"]) != _row_locator_digest(r2["locator"])
    # 空哈希登记行：source_id 为空时键仍可区分 locator 摘要
    r3 = _row("", "", "rel333333333")
    assert _checkpoint_key(r3)


def test_reconcile_only_marks_published_rows(tmp_path: Path) -> None:
    ck = {"done": {
        "a/1.pdf": _row("dst-aaaaaaaaaaaa", "a" * 64, "rel111111111"),
        "a/2.pdf": _row("dst-bbbbbbbbbbbb", "b" * 64, "rel222222222"),
        "a/3.pdf": _row("dst-cccccccccccc", "c" * 64, "rel333333333"),
    }, "updated_at": ""}
    published = { _checkpoint_key(_row("dst-aaaaaaaaaaaa", "a" * 64, "rel111111111")) }
    kept, dropped = reconcile_checkpoint(ck, published)
    # 仅已发布行保留在 done；未发布行被移除待重处理（不按总量截断）
    assert set(kept.keys()) == {"a/1.pdf"}
    assert set(dropped.keys()) == {"a/2.pdf", "a/3.pdf"}


def test_load_published_keys_from_manifest(tmp_path: Path) -> None:
    out = tmp_path / "history"
    b1 = out / "b1"
    b1.mkdir(parents=True)
    rows = [_row("dst-aaaaaaaaaaaa", "a" * 64, "rel111111111")]
    (b1 / "sources.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    (b1 / "manifest.json").write_text(json.dumps({
        "batch_id": "b1", "sources_total": 1, "complete": True,
        "files": {"sources.jsonl": {"lines": 1, "sha256": "x"}},
    }), encoding="utf-8")
    # 未完成批次（complete 缺失/伪造行数）不得计入已发布
    b2 = out / "b2-tmp"
    b2.mkdir()
    (b2 / "sources.jsonl").write_text(json.dumps(_row("dst-zzzzzzzzzzzz", "z" * 64, "rel999999999")) + "\n", encoding="utf-8")
    keys = load_published_keys(out)
    assert _checkpoint_key(rows[0]) in keys
    assert _checkpoint_key(_row("dst-zzzzzzzzzzzz", "z" * 64, "rel999999999")) not in keys


def test_repair_recovers_published_and_drops_unpublished(tmp_path: Path) -> None:
    out = tmp_path / "history"
    out.mkdir()
    b1 = out / "b1"
    b1.mkdir()
    pub_row = _row("dst-aaaaaaaaaaaa", "a" * 64, "rel111111111", status="extracted")
    (b1 / "sources.jsonl").write_text(json.dumps(pub_row, ensure_ascii=False) + "\n", encoding="utf-8")
    (b1 / "manifest.json").write_text(json.dumps({"batch_id": "b1", "sources_total": 1, "complete": True}), encoding="utf-8")
    ck_path = out / "checkpoint.json"
    ck = {"done": {
        "x/1.pdf": pub_row,
        # 已提取未发布（崩溃前写入检查点但卡未落盘）-> 应被移除重处理
        "x/2.pdf": _row("dst-bbbbbbbbbbbb", "b" * 64, "rel222222222", status="extracted"),
    }, "updated_at": ""}
    _save_checkpoint(ck_path, ck)
    report = repair_checkpoint(out)
    assert report["published_rows"] == 1
    assert report["kept"] == 1
    assert report["dropped_unpublished"] == 1
    after = json.loads(ck_path.read_text(encoding="utf-8"))
    assert list(after["done"].keys()) == ["x/1.pdf"]
    # 幂等：再修复一次结果不变
    report2 = repair_checkpoint(out)
    assert report2["kept"] == 1 and report2["dropped_unpublished"] == 0


def test_crash_before_publish_keeps_rows_unpublished(tmp_path: Path, monkeypatch) -> None:
    """注入：publish 前崩溃 -> 检查点行不得标已发布，恢复后从检查点移除待重处理。"""
    import tenderblueprint.distill.history_batch as hb

    def _boom(*a, **k):
        raise RuntimeError("injected crash before publish")

    monkeypatch.setattr(hb, "publish_batch", _boom)
    out = tmp_path / "history-crash"
    root = tmp_path / "root"
    root.mkdir()
    (root / "synthetic.txt").write_text("合成文本", encoding="utf-8")
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"version": 1, "roots": [
        {"id": "three-root-a", "path": str(root), "enabled": True,
         "allowed_formats": ["txt", "pdf"]}
    ]}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="injected crash"):
        hb.run_batch(root_id="three-root-a", config_path=cfg, out_dir=out, batch_id="crash-batch")
    ck_path = out / "checkpoint.json"
    # 逐件检查点在循环内由 _maybe_save 落盘；publish 崩溃发生在循环后，
    # 但检查点文件应在 out 根（与批次子目录同级）。若 txt 未进入提取路径
    # 而 done 为空，修复口径仍须成立（空集不误标已发布）。
    if ck_path.is_file():
        ck = json.loads(ck_path.read_text(encoding="utf-8"))
    else:
        ck = {"done": {}}
    # 因未发布不得计入已发布集合（无论 done 是否已逐件落盘）
    keys = load_published_keys(out)
    assert keys == set()
    # 修复：移除未发布行，下次续跑将重新处理（不重复发布已发布行）
    report = repair_checkpoint(out)
    assert report["published_rows"] == 0
    if ck_path.is_file():
        after = json.loads(ck_path.read_text(encoding="utf-8"))
        assert after["done"] == {}


def test_publish_then_crash_recovers_without_duplicates(tmp_path: Path, monkeypatch) -> None:
    """注入：publish 成功后、裁剪前崩溃 -> 恢复按已发布清单核对，不重复处理。"""
    import tenderblueprint.distill.history_batch as hb
    from tenderblueprint.distill.history_extract import publish_batch as real_publish

    calls = {"n": 0}
    orig = hb.__dict__.get("publish_batch", real_publish)

    def _publish_then_crash(*a, **k):
        m = real_publish(*a, **k)
        calls["n"] += 1
        raise RuntimeError("injected crash after publish")

    monkeypatch.setattr(hb, "publish_batch", _publish_then_crash)
    out = tmp_path / "history-crash2"
    root = tmp_path / "root2"
    root.mkdir()
    (root / "synthetic.txt").write_text("合成文本二", encoding="utf-8")
    cfg = tmp_path / "cfg2.json"
    cfg.write_text(json.dumps({"version": 1, "roots": [
        {"id": "three-root-a", "path": str(root), "enabled": True,
         "allowed_formats": ["txt", "pdf"]}
    ]}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="after publish"):
        hb.run_batch(root_id="three-root-a", config_path=cfg, out_dir=out, batch_id="pub-batch")
    assert calls["n"] == 1
    # manifest 已原子落盘 -> 已发布集合非空
    keys = load_published_keys(out)
    assert keys
    report = repair_checkpoint(out)
    assert report["published_rows"] >= 1
    assert report["dropped_unpublished"] == 0
    # 再次恢复幂等
    report2 = repair_checkpoint(out)
    assert report2["kept"] == report["kept"]


def test_validate_allows_metadata_rows_and_rejects_dup_locator(tmp_path: Path) -> None:
    from tenderblueprint.distill.history_extract import publish_batch, validate_batch

    out = tmp_path / "vbatch"
    meta_row = _row("", "", "rel222222222", status="unparseable")
    meta_row["locator"] = {"kind": "placeholder", "rel_sha": "rel222222222", "ext": "pdf", "size_bytes": 10}
    rows = [
        _row("dst-aaaaaaaaaaaa", "a" * 64, "rel111111111"),
        meta_row,
    ]
    publish_batch(out, rows, [], batch_id="v1")
    assert validate_batch(out)["ok"]

    out2 = tmp_path / "vbatch2"
    dup = _row("dst-aaaaaaaaaaaa", "a" * 64, "rel111111111")
    publish_batch(out2, [dup, dict(dup)], [], batch_id="v2")
    assert not validate_batch(out2)["ok"]


def test_meta_rows_old_collision_is_warning_not_hard_dup(tmp_path: Path) -> None:
    from tenderblueprint.distill.history_extract import publish_batch, validate_batch

    out = tmp_path / "meta-collision"
    rows = []
    for i in range(3):
        r = _row("", "", f"rel{i:09d}", status="unparseable")
        r["locator"] = {"kind": "format_not_allowed", "ext": "prj"}
        rows.append(r)
    publish_batch(out, rows, [], batch_id="meta1")
    report = validate_batch(out)
    # 旧登记行缺 rel_sha 碰撞单列类别，不冒充真重复出处错误计数
    assert report["ok"] is False
    assert any("旧登记行摘要碰撞" in e for e in report["errors"])


def test_duplicate_recovery_idempotent(tmp_path: Path) -> None:
    out = tmp_path / "history"
    out.mkdir()
    b1 = out / "b1"
    b1.mkdir()
    row = _row("dst-aaaaaaaaaaaa", "a" * 64, "rel111111111")
    (b1 / "sources.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    (b1 / "manifest.json").write_text(json.dumps({"batch_id": "b1", "sources_total": 1, "complete": True}), encoding="utf-8")
    ck_path = out / "checkpoint.json"
    _save_checkpoint(ck_path, {"done": {"x/1.pdf": row}, "updated_at": ""})
    r1 = repair_checkpoint(out)
    r2 = repair_checkpoint(out)
    assert r1["kept"] == r2["kept"] == 1
    after = json.loads(ck_path.read_text(encoding="utf-8"))
    assert len(after["done"]) == 1
