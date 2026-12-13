"""S51 隔离页重分区合成测试：临时 sqlite + 假图像，不读真实资料/不渲染真 PDF。"""
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from scripts import book_regions as regions


def _kinds_boxes(regs):
    return [(r["kind"], tuple(r["box"]) if r["box"] is not None else None) for r in regs]


# ---------------------------------------------------------------------------
# 分区纯函数：单栏 / 双栏 / 通栏 / 跨栏 / 图注图区 / 截断 / 待核
# ---------------------------------------------------------------------------

def test_single_column_body_two_chunks():
    page = {"page_id": "dst-t#p1", "flags": [], "issues": []}
    regs = regions.partition_page(page, (800, 2000), 0, max_region_height=1000)
    assert _kinds_boxes(regs) == [("body", (0, 0, 800, 1000)), ("body", (0, 1000, 800, 2000))]
    assert [r["reading_order"] for r in regs] == [1, 2]
    assert regions.validate_regions(regs, (800, 2000)) is True


def test_two_column_left_then_right_and_split_point():
    page = {"page_id": "dst-t#p1", "flags": ["order_uncertain"]}
    regs = regions.partition_page(page, (1000, 1200), 0, layout={"split_x": 0.4},
                                  max_region_height=None)
    assert _kinds_boxes(regs) == [
        ("column_left", (0, 0, 400, 1200)), ("column_right", (400, 0, 1000, 1200))]


def test_full_width_heading_band_carves_columns():
    page = {"page_id": "dst-t#p1", "flags": ["order_uncertain"]}
    regs = regions.partition_page(page, (1000, 1200), 0, max_region_height=None,
                                   layout={"columns": 2, "title_box": [0, 0.1, 1, 0.2]})
    assert _kinds_boxes(regs) == [
        ("column_left", (0, 0, 500, 120)),
        ("column_right", (500, 0, 1000, 120)),
        ("heading_full_width", (0, 120, 1000, 240)),
        ("column_left", (0, 240, 500, 1200)),
        ("column_right", (500, 240, 1000, 1200)),
    ]


def test_cross_column_table_band_without_title():
    page = {"page_id": "dst-t#p1", "categories": ["two_column", "table"]}
    regs = regions.partition_page(page, (1000, 1200), 90, max_region_height=None,
                                   layout={"table_box": [0, 0.5, 1, 0.6]})
    assert _kinds_boxes(regs) == [
        ("column_left", (0, 0, 500, 600)),
        ("column_right", (500, 0, 1000, 600)),
        ("table_cross_column", (0, 600, 1000, 720)),
        ("column_left", (0, 720, 500, 1200)),
        ("column_right", (500, 720, 1000, 1200)),
    ]


def test_single_column_table_zone_kind():
    page = {"page_id": "dst-t#p1", "categories": ["table"]}
    regs = regions.partition_page(page, (800, 1000), 0, max_region_height=None,
                                   layout={"table_box": [0, 0.4, 1, 0.7]})
    assert _kinds_boxes(regs) == [
        ("body", (0, 0, 800, 400)), ("table", (0, 400, 800, 700)), ("body", (0, 700, 800, 1000))]


def test_caption_and_figure_exact_zones_ordered_by_y():
    page = {"page_id": "dst-t#p1", "categories": ["caption", "table"]}
    layout = {"zones": [
        {"kind": "figure", "box": [0.1, 0.3, 0.9, 0.5]},
        {"kind": "caption", "box": [0.1, 0.5, 0.9, 0.55]},
    ]}
    regs = regions.partition_page(page, (1000, 1000), 0, layout=layout)
    assert [r["kind"] for r in regs] == ["body", "figure", "caption", "body"]
    assert regs[1]["box"] == [100, 300, 900, 500]
    assert regs[2]["box"] == [100, 500, 900, 550]


def test_cross_column_table_without_box_is_pending_not_guessed():
    page = {"page_id": "dst-t#p1", "categories": ["two_column", "table"]}
    regs = regions.partition_page(page, (1000, 1200), 0)
    assert len(regs) == 1
    assert regs[0]["kind"] == "pending_layout" and regs[0]["pending"] is True
    assert regs[0]["source"] == "needs_layout:cross_column_table"


def test_missing_caption_without_zone_is_pending_caption():
    page = {"page_id": "dst-t#p1", "issues": ["missing_caption"]}
    regs = regions.partition_page(page, (800, 1000), 0)
    assert regs[-1]["kind"] == "caption_pending" and regs[-1]["box"] is None
    assert regs[-1]["pending"] is True
    with_caption = regions.partition_page(
        page, (800, 1000), 0, layout={"caption_box": [0.2, 0.8, 0.8, 0.85]})
    assert any(r["kind"] == "caption" for r in with_caption)


def test_truncated_table_splits_more_finely():
    page = {"page_id": "dst-t#p1", "categories": ["table"], "issues": ["truncated"]}
    regs = regions.partition_page(page, (800, 1000), 0, max_region_height=1000)
    assert [r["kind"] for r in regs] == ["body", "body"]  # body 区不变
    page2 = {"page_id": "dst-t#p1", "categories": ["two_column", "table"], "issues": ["truncated"]}
    regs2 = regions.partition_page(page2, (1000, 1200), 0, max_region_height=1000,
                                   layout={"table_box": [0, 0.4, 1, 0.9]})
    table = [r for r in regs2 if r["kind"] == "table_cross_column"]
    assert len(table) == 2 and table[0]["box"][3] < 1200


def test_empty_text_single_body_and_problem_type():
    page = {"page_id": "dst-t#p1", "issues": ["empty_output"]}
    regs = regions.partition_page(page, (800, 1000), 0, max_region_height=None)
    assert _kinds_boxes(regs) == [("body", (0, 0, 800, 1000))]
    assert regions.problem_type(["empty_output"], set()) == "empty_text"


# ---------------------------------------------------------------------------
# 边界：rotation / 尺寸 / 重叠 / 重复 / 非法版面
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("angle,ok", [
    (0, True), (90, True), (180, True), (270, True), (-90, True), (450, True),
    (45, False), (1, False), (30, False), ("90", False), (90.0, False), (None, False),
])
def test_rotation_normalization(angle, ok):
    if ok:
        assert regions.normalize_rotation(angle) == angle % 360
    else:
        with pytest.raises(ValueError, match="invalid_rotation"):
            regions.normalize_rotation(angle)


def test_partition_rejects_bad_rotation_and_size():
    page = {"page_id": "dst-t#p1"}
    with pytest.raises(ValueError, match="invalid_rotation"):
        regions.partition_page(page, (800, 1000), 45)
    with pytest.raises(ValueError, match="invalid_size"):
        regions.partition_page(page, (800.5, 1000), 0)
    with pytest.raises(ValueError, match="invalid_size"):
        regions.partition_page(page, (0, 1000), 0)
    with pytest.raises(ValueError, match="invalid_size"):
        regions.partition_page(page, (800,), 0)


def test_overlapping_bands_and_bad_layout_rejected():
    page = {"page_id": "dst-t#p1", "categories": ["two_column"]}
    bad = {"columns": 2, "title_box": [0, 0.1, 1, 0.5], "table_box": [0, 0.4, 1, 0.6]}
    with pytest.raises(ValueError, match="纵向重叠"):
        regions.partition_page(page, (1000, 1000), 0, layout=bad)
    with pytest.raises(ValueError, match="全宽"):
        regions.partition_page(page, (1000, 1000), 0,
                               layout={"title_box": [0.1, 0.1, 0.9, 0.2]})
    with pytest.raises(ValueError, match="栏"):
        regions.partition_page(page, (1000, 1000), 0, layout={"columns": 3})


def test_duplicate_exact_zone_deduped_and_validate_rejects_bad_regions():
    page = {"page_id": "dst-t#p1"}
    layout = {"zones": [{"kind": "caption", "box": [0, 0, 1, 1]}]}
    regs = regions.partition_page(page, (100, 100), 0, layout=layout)
    assert len(regs) == 1 and regs[0]["kind"] == "caption"  # 整页重复框只留一份
    bad = [{"id": "x#r1", "kind": "body", "box": [0, 0, 101, 10],
            "reading_order": 1, "source": "t", "pending": False}]
    with pytest.raises(ValueError, match="越界"):
        regions.validate_regions(bad, (100, 100))
    dup = [dict(bad[0], box=[0, 0, 100, 10]),
           dict(bad[0], box=[0, 0, 100, 10], id="x#r2", reading_order=2)]
    with pytest.raises(ValueError, match="重复"):
        regions.validate_regions(dup, (100, 100))


def test_duplicate_page_ids_and_boxes_not_guessed():
    # 跨栏表格待核页 + 精确区完全重复：finish 去重，pending 保留待核而非猜框
    page = {"page_id": "dst-t#p1", "categories": ["two_column", "table"]}
    regs = regions.partition_page(page, (1000, 1000), 0, layout={"caption_box": [0, 0, 1, 1]})
    assert regs[0]["kind"] == "pending_layout"
    assert all(r["box"] != [0, 0, 1000, 1000] or r["pending"] for r in regs[1:])


# ---------------------------------------------------------------------------
# 只读清点：s38 校验和、哈希不变、损坏拒绝；独立库落盘
# ---------------------------------------------------------------------------

def _record(page_id="dst-t#p1", **over):
    rec = {"page_id": page_id, "root_id": "root-a", "source_id": "dst-t", "page": 1,
           "rotation": 0, "size": [800, 1000], "issues": ["truncated"],
           "hints": ["table"], "response": "真实正文不应进入计划页",
           "retry_boxes": [[0, 0, 800, 500]], "held": False}
    rec.update(over)
    return rec


def _make_queue(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    with conn:
        conn.execute("CREATE TABLE meta(config TEXT)")
        conn.execute("CREATE TABLE pages(id TEXT PRIMARY KEY, root TEXT, book TEXT,"
                     " status TEXT, record TEXT, checksum TEXT)")
        for page_id, status, rec in rows:
            raw = json.dumps(rec, ensure_ascii=False)
            check = regions.signature([page_id, status, raw])
            conn.execute("INSERT INTO pages VALUES (?,?,?,?,?,?)",
                         (page_id, rec.get("root_id"), rec.get("source_id"), status, raw, check))
    conn.close()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_load_isolated_records_read_only_and_hash_unchanged(tmp_path):
    queue = tmp_path / "s38" / "queue.sqlite"
    digest = _make_queue(queue, [
        ("dst-t#p2", "isolated", _record("dst-t#p2", page=2)),
        ("dst-t#p1", "review", _record("dst-t#p1")),
        ("dst-u#p1", "isolated", _record("dst-u#p1", root_id="root-b")),
    ])
    records = regions.load_isolated_records(queue)
    assert [r["page_id"] for r in records] == ["dst-t#p2", "dst-u#p1"]  # 只 isolated
    assert records[0]["root_id"] == "root-a"
    assert hashlib.sha256(queue.read_bytes()).hexdigest() == digest


def test_load_isolated_records_rejects_corrupt(tmp_path):
    queue = tmp_path / "queue.sqlite"
    _make_queue(queue, [("dst-t#p1", "isolated", _record())])
    conn = sqlite3.connect(queue)
    with conn:
        conn.execute("UPDATE pages SET record='bad' WHERE id='dst-t#p1'")
    conn.close()
    with pytest.raises(ValueError, match="损坏"):
        regions.load_isolated_records(queue)


# ---------------------------------------------------------------------------
# 试验计划：排除留验、40 上限、分层、旧坐标、两轮上限、尝试留存、对照统计
# ---------------------------------------------------------------------------

def _plan_records(n=60):
    out = []
    for i in range(1, n + 1):
        root = "root-a" if i <= 30 else "root-b"
        issues = ["truncated"] if i % 2 else ["empty_output"]
        entry = _record(f"dst-t#p{i}", page=i, root_id=root, issues=issues,
                        hints=["table"] if i % 2 else [], rotation=0,
                        size=[800, 1000])
        raw = json.dumps(entry, ensure_ascii=False)
        out.append({"page_id": entry["page_id"], "root_id": root, "source_id": "dst-t",
                    "status": "isolated", "record": entry, "record_raw": raw,
                    "checksum": regions.signature([entry["page_id"], "isolated", raw])})
    return out


def test_plan_excludes_held_and_caps_at_40(tmp_path):
    held = {f"dst-t#p{i}" for i in range(1, 17)}  # 模拟 16 页留验
    plan = regions.build_plan(_plan_records(60), held)
    assert plan["excluded_held"] == 16
    assert len(plan["trial_page_ids"]) == 40
    assert all(pid not in held for pid in plan["trial_page_ids"])
    ranks = sorted(p["trial_rank"] for p in plan["pages"] if p["in_trial"])
    assert ranks == list(range(1, 41))


def test_plan_stratified_by_root_and_problem_type():
    # _plan_records 首 30 页均为 root-a，12 页全同根；第 1 轮先覆盖两类问题。
    plan = regions.build_plan(_plan_records(12), set())
    trial = [p for p in plan["pages"] if p["in_trial"]]
    first_round = [p for p in trial if p["trial_rank"] <= 2]
    assert {p["problem_type"] for p in first_round} == {"empty_text", "table_truncated"}
    combos = {(p["root_id"], p["problem_type"]) for p in trial}
    assert combos == {("root-a", "empty_text"), ("root-a", "table_truncated")}
    assert [p["trial_rank"] for p in sorted(trial, key=lambda p: p["trial_rank"])] == list(range(1, 13))
    # 跨根分层：31..60 页均为 root-b，预览前列必含两根（轮转首轮各出一位）。
    plan60 = regions.build_plan(_plan_records(60), set())
    first4 = [p for p in plan60["pages"] if p["trial_rank"] is not None and p["trial_rank"] <= 4]
    assert {(p["root_id"], p["problem_type"]) for p in first4} == {
        ("root-a", "empty_text"), ("root-a", "table_truncated"),
        ("root-b", "empty_text"), ("root-b", "table_truncated")}


def test_plan_keeps_old_boxes_only_as_reference_and_no_body_text():
    recs = _plan_records(3)
    plan = regions.build_plan(recs, set())
    entry = plan["pages"][0]
    assert entry["old_retry_boxes"] == [[0, 0, 800, 500]]
    assert "旧" not in json.dumps(entry["regions"]).lower()
    blob = json.dumps(plan, ensure_ascii=False)
    assert "真实正文不应进入计划页" not in blob  # 元数据清单不含正文
    assert plan["comparison"] == {"repaired": 0, "new_errors": 0, "not_improved": 0,
                                  "pending_review": 3, "total": 3}


def test_plan_invalid_pages_flagged_not_guessed():
    recs = [{"page_id": "dst-t#p1", "root_id": "r", "source_id": "dst-t",
             "status": "isolated",
             "record": _record(rotation=45, size=[800, 1000]),
             "record_raw": "{}", "checksum": "x"}]
    plan = regions.build_plan(recs, set())
    entry = plan["pages"][0]
    assert entry["status"] == "invalid" and "invalid_rotation" in entry["notes"]
    assert entry["in_trial"] is False  # 不入真实试跑清单
    assert plan["trial_page_ids"] == []


def test_plan_deterministic_regardless_of_input_order():
    recs = _plan_records(10)
    a = regions.build_plan(recs, set(), generated_at="T")
    b = regions.build_plan(list(reversed(recs)), set(), generated_at="T")
    assert a["trial_page_ids"] == b["trial_page_ids"]
    assert a["plan_signature"] == b["plan_signature"]


def _regions_db(tmp_path):
    queue = tmp_path / "queue.sqlite"
    recs = [
        ("dst-t#p1", "isolated", _record("dst-t#p1", issues=["truncated"], hints=["table"])),
        ("dst-t#p2", "isolated", _record("dst-t#p2", issues=["empty_output"], hints=[], size=[800, 1000])),
    ]
    _make_queue(queue, recs)
    loaded = regions.load_isolated_records(queue)
    plan = regions.build_plan(loaded, {"dst-t#p9"})
    db_path = tmp_path / "regions.sqlite"
    conn = regions.open_regions_db(db_path, source_queue=queue)
    saved = regions.save_plan(conn, plan, records_by_id={r["page_id"]: r for r in loaded})
    return conn, db_path, plan, saved


def _register_round(conn, page_id, regs, round_no, issues):
    """登记本轮全部非 pending 分区，返回最后一区登记后的 outcome。"""
    outcome = "pending_review"
    for reg in regs:
        if reg["pending"]:
            continue
        outcome = regions.record_attempt(conn, page_id, round_no, reg["id"],
                                         "分区返回文本", issues=list(issues))
    return outcome


def test_save_plan_idempotent_and_preserves_original(tmp_path):
    conn, db_path, plan, saved = _regions_db(tmp_path)
    assert saved == {"inserted": 2, "skipped": 0}
    again = regions.save_plan(conn, plan, records_by_id={})
    assert again == {"inserted": 0, "skipped": 2}
    raw = conn.execute("SELECT original_record FROM pages WHERE page_id='dst-t#p1'").fetchone()[0]
    assert json.loads(raw)["response"] == "真实正文不应进入计划页"  # 原始记录原样保留(仅库内)
    assert regions.load_attempts(conn) == []
    conn.close()


def test_save_plan_rejects_changed_source(tmp_path):
    conn, _, plan, _ = _regions_db(tmp_path)
    plan2 = json.loads(json.dumps(plan))
    plan2["pages"][0]["original_checksum"] = "changed"
    with pytest.raises(ValueError, match="变化"):
        regions.save_plan(conn, plan2, records_by_id={})
    conn.close()


def test_record_attempt_two_round_limit_and_duplicate_rejected(tmp_path):
    conn, _, plan, _ = _regions_db(tmp_path)
    regs = plan["pages"][0]["regions"]
    rid = regs[0]["id"]
    # 多分区页只登记首区不得判修复：须本轮全部非 pending 区齐全
    partial = regions.record_attempt(conn, "dst-t#p1", 1, rid, "分区返回文本", issues=[])
    assert partial == "pending_review"
    outcome = _register_round(conn, "dst-t#p1", regs[1:], 1, [])
    assert outcome == "repaired"
    _register_round(conn, "dst-t#p1", regs, 2, ["truncated"])
    with pytest.raises(ValueError, match="两轮"):
        regions.record_attempt(conn, "dst-t#p1", 3, rid, "第三轮", issues=[])
    with pytest.raises(ValueError, match="重复"):
        regions.record_attempt(conn, "dst-t#p1", 1, rid, "重复登记", issues=[])
    conn.close()


def test_record_attempt_partial_regions_stay_pending(tmp_path):
    # M1：多分区页部分区域有新错误，未齐全前不得记新增错误/未改善
    conn, _, plan, _ = _regions_db(tmp_path)
    regs = plan["pages"][1]["regions"]
    assert len([r for r in regs if not r["pending"]]) > 1
    first = regions.record_attempt(conn, "dst-t#p2", 1, regs[0]["id"], "首区返回",
                                   issues=["garbled"])
    assert first == "pending_review"
    stored = conn.execute(
        "SELECT outcome FROM pages WHERE page_id='dst-t#p2'").fetchone()[0]
    assert stored == "pending_review"
    final = _register_round(conn, "dst-t#p2", regs[1:], 1, ["garbled"])
    assert final == "new_errors"
    conn.close()


def test_record_attempt_coverage_accumulates_across_rounds(tmp_path):
    # 覆盖可跨轮累计：第 1 轮部分区 + 第 2 轮其余区补齐后按第 2 轮问题定论
    conn, _, plan, _ = _regions_db(tmp_path)
    regs = plan["pages"][1]["regions"]
    active = [r for r in regs if not r["pending"]]
    assert len(active) > 1
    first = regions.record_attempt(conn, "dst-t#p2", 1, active[0]["id"], "首区返回", issues=[])
    assert first == "pending_review"
    outcome = "pending_review"
    for reg in active[1:]:
        outcome = regions.record_attempt(conn, "dst-t#p2", 2, reg["id"], "其余区返回", issues=[])
    assert outcome == "repaired"
    conn.close()


def test_record_attempt_partial_second_round_keeps_other_region_issues(tmp_path):
    # 第 2 轮只重试部分区：其余区沿用第 1 轮问题，不得因局部无问题判修复
    conn, _, plan, _ = _regions_db(tmp_path)
    regs = [r for r in plan["pages"][1]["regions"] if not r["pending"]]
    assert len(regs) > 1
    _register_round(conn, "dst-t#p2", regs, 1, ["garbled"])
    outcome = regions.record_attempt(conn, "dst-t#p2", 2, regs[0]["id"], "局部重试", issues=[])
    assert outcome == "new_errors"
    conn.close()


def test_attempts_retained_and_stats_channels(tmp_path):
    conn, _, plan, _ = _regions_db(tmp_path)
    _register_round(conn, "dst-t#p1", plan["pages"][0]["regions"], 1, [])
    _register_round(conn, "dst-t#p2", plan["pages"][1]["regions"], 1, ["garbled"])
    attempts = regions.load_attempts(conn)
    expect = sum(len([r for r in p["regions"] if not r["pending"]]) for p in plan["pages"])
    assert len(attempts) == expect  # 原始返回全部留存（每区一轮一条）
    assert attempts[0]["response"] == "分区返回文本"
    assert any(a["issues"] == ["garbled"] for a in attempts)
    stats = regions.comparison_stats(conn)
    assert stats == {"repaired": 1, "new_errors": 1, "not_improved": 0,
                     "pending_review": 0, "total": 2}
    conn.close()


def test_classify_outcome_matrix():
    f = regions.classify_outcome
    assert f(["truncated"], []) == "repaired"
    assert f(["truncated"], ["truncated", "garbled"]) == "new_errors"
    assert f(["truncated"], ["truncated"]) == "not_improved"
    assert f(["truncated"], None) == "pending_review"
    assert f([], []) == "pending_review"


def test_open_regions_db_rejects_config_change(tmp_path):
    _regions_db(tmp_path)
    conn = regions.open_regions_db(tmp_path / "regions.sqlite")
    with conn:
        conn.execute("UPDATE meta SET value='{}' WHERE key='config'")
    conn.close()
    with pytest.raises(ValueError, match="配置变化"):
        regions.open_regions_db(tmp_path / "regions.sqlite")


# ---------------------------------------------------------------------------
# 预览裁切（假图像）与 CLI --plan-only（假路径，临时区）
# ---------------------------------------------------------------------------

class _FakeCrop:
    def __init__(self, box):
        self.box = box

    def save(self, path, format=None):
        Path(path).write_bytes(b"fake-png:" + str(self.box).encode())


class _FakeImage:
    def __init__(self, size):
        self.size = size
        self.boxes = []

    def crop(self, box):
        self.boxes.append(tuple(box))
        return _FakeCrop(box)


def test_preview_crops_writes_private_files_only(tmp_path):
    image = _FakeImage((1000, 1200))
    regs = regions.partition_page({"page_id": "dst-t#p1", "categories": ["table"]},
                                  (1000, 1200), 0, layout={"table_box": [0, 0.5, 1, 0.6]})
    out = tmp_path / "preview"
    result = regions.write_preview_crops(image, regs, out, "dst-t#p1")
    assert result["skipped"] == 0
    assert len(result["files"]) == len(regs)
    assert all((out / name).is_file() for name in result["files"])
    assert all("/" not in name and "\\" not in name for name in result["files"])
    # pending 区不写文件
    pending = regions.partition_page(
        {"page_id": "dst-t#p1", "categories": ["two_column", "table"]}, (1000, 1200), 0)
    result2 = regions.write_preview_crops(image, pending, out, "dst-t#p1")
    assert result2["files"] == [] and result2["skipped"] == 1


def test_cli_plan_only_end_to_end(tmp_path, capsys):
    queue = tmp_path / "queue.sqlite"
    _make_queue(queue, [
        ("dst-t#p%d" % i, "isolated",
         _record(f"dst-t#p{i}", page=i,
                 issues=["truncated"] if i % 2 else ["empty_output"],
                 hints=["table"] if i % 2 else []))
        for i in range(1, 6)
    ])
    digest_before = hashlib.sha256(queue.read_bytes()).hexdigest()
    held = tmp_path / "held.json"
    held.write_text(json.dumps({"jobs": [{"page_id": "dst-t#p2"}]}), encoding="utf-8")
    db = tmp_path / "s51" / "regions.sqlite"
    rc = regions.main(["--queue", str(queue), "--held", str(held), "--db", str(db),
                       "--plan-only", "--limit", "200"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["excluded_held"] == 1 and out["trial_count"] == 4  # 40 硬上限内全选
    assert hashlib.sha256(queue.read_bytes()).hexdigest() == digest_before  # s38 只读
    plan = json.loads((tmp_path / "s51" / "plan.json").read_text(encoding="utf-8"))
    assert "dst-t#p2" not in plan["trial_page_ids"]
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM pages").fetchone() == (4,)


def test_cli_without_plan_only_rejected(tmp_path):
    queue = tmp_path / "queue.sqlite"
    _make_queue(queue, [("dst-t#p1", "isolated", _record())])
    held = tmp_path / "held.json"
    held.write_text(json.dumps({"jobs": []}), encoding="utf-8")
    with pytest.raises(SystemExit):
        regions.main(["--queue", str(queue), "--held", str(held),
                      "--db", str(tmp_path / "r.sqlite")])


# ---------------------------------------------------------------------------
# 复审回归：H2 同文件守卫 / M2 缺校验和与分类异常 / M5 仓外输出守卫
# ---------------------------------------------------------------------------

def test_open_regions_db_rejects_same_file_as_source(tmp_path):
    queue = tmp_path / "queue.sqlite"
    digest = _make_queue(queue, [("dst-t#p1", "isolated", _record())])
    with pytest.raises(ValueError, match="同一文件"):
        regions.open_regions_db(queue, source_queue=queue)
    assert hashlib.sha256(queue.read_bytes()).hexdigest() == digest
    conn = sqlite3.connect(queue)
    names = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','index')")}
    conn.close()
    assert "attempts" not in names and "idx_attempts_page" not in names  # 未建表未写入


def test_open_regions_db_rejects_hardlink_alias(tmp_path):
    import os
    queue = tmp_path / "queue.sqlite"
    digest = _make_queue(queue, [("dst-t#p1", "isolated", _record())])
    alias = tmp_path / "queue-alias.sqlite"
    try:
        os.link(queue, alias)
    except OSError:
        pytest.skip("当前文件系统不支持硬链接")
    with pytest.raises(ValueError, match="同一文件"):
        regions.open_regions_db(alias, source_queue=queue)
    assert hashlib.sha256(queue.read_bytes()).hexdigest() == digest


def test_open_regions_db_rejects_case_variant_alias(tmp_path):
    import os
    queue = tmp_path / "queue.sqlite"
    digest = _make_queue(queue, [("dst-t#p1", "isolated", _record())])
    variant = Path(str(queue).replace("queue.sqlite", "QUEUE.SQLITE"))
    try:
        alias_exists = os.path.samefile(variant, queue)
    except OSError:
        alias_exists = False
    if not alias_exists:
        pytest.skip("当前文件系统无大小写别名")
    with pytest.raises(ValueError, match="同一文件"):
        regions.open_regions_db(variant, source_queue=queue)
    assert hashlib.sha256(queue.read_bytes()).hexdigest() == digest


def test_open_regions_db_registers_and_verifies_source_identity(tmp_path):
    queue = tmp_path / "queue.sqlite"
    _make_queue(queue, [("dst-t#p1", "isolated", _record())])
    db_path = tmp_path / "regions.sqlite"
    conn = regions.open_regions_db(db_path, source_queue=queue)
    registered = conn.execute(
        "SELECT value FROM meta WHERE key='source_queue_identity'").fetchone()
    assert registered is not None and json.loads(registered[0])["st_ino"] > 0
    conn.close()
    other = tmp_path / "other.sqlite"
    _make_queue(other, [("dst-t#p1", "isolated", _record())])
    with pytest.raises(ValueError, match="源队列身份变化"):
        regions.open_regions_db(db_path, source_queue=other)
    queue.unlink()
    with pytest.raises(ValueError, match="已被替换或消失"):
        regions.open_regions_db(db_path)


def test_load_isolated_records_rejects_missing_checksum(tmp_path):
    queue = tmp_path / "queue.sqlite"
    _make_queue(queue, [("dst-t#p1", "isolated", _record())])
    conn = sqlite3.connect(queue)
    with conn:
        conn.execute("UPDATE pages SET checksum=NULL WHERE id='dst-t#p1'")
    conn.close()
    with pytest.raises(ValueError, match="checksum 缺失"):
        regions.load_isolated_records(queue)


def test_categories_failure_surfaces_and_marks_page_pending(tmp_path, monkeypatch):
    import tenderblueprint.distill.books as books_mod

    def boom(page):
        raise RuntimeError("分类探针失败")

    monkeypatch.setattr(books_mod, "page_sample_categories", boom)
    # partition_page 层：异常上抛，不静默
    with pytest.raises(RuntimeError, match="分类探针失败"):
        regions.partition_page({"page_id": "dst-t#p1"}, (800, 1000), 0)
    # build_plan 层：该页标 pending_review + categories_error，不入试跑清单
    loaded = [{"page_id": "dst-t#p1", "root_id": "r", "source_id": "dst-t",
               "status": "isolated", "record": _record(rotation=0, size=[800, 1000]),
               "record_raw": "{}", "checksum": "x"}]
    plan = regions.build_plan(loaded, set())
    entry = plan["pages"][0]
    assert entry["status"] == "pending_review"
    assert "categories_error" in entry["notes"]
    assert entry["in_trial"] is False and plan["trial_page_ids"] == []


def test_outputs_inside_repo_rejected(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    inside = repo / "regions.sqlite"
    with pytest.raises(ValueError, match="unsafe_output"):
        regions.ensure_output_outside_repo(inside)
    with pytest.raises(ValueError, match="unsafe_output"):
        regions.open_regions_db(inside)
    image = _FakeImage((100, 100))
    regs = regions.partition_page({"page_id": "dst-t#p1"}, (100, 100), 0, max_region_height=None)
    with pytest.raises(ValueError, match="unsafe_output"):
        regions.write_preview_crops(image, regs, repo / "preview", "dst-t#p1")
    assert not inside.exists()
    assert not (repo / "preview").exists()


def test_cli_rejects_db_inside_repo(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    queue = tmp_path / "queue.sqlite"
    _make_queue(queue, [("dst-t#p1", "isolated", _record())])
    held = tmp_path / "held.json"
    held.write_text(json.dumps({"jobs": []}), encoding="utf-8")
    with pytest.raises(SystemExit):
        regions.main(["--queue", str(queue), "--held", str(held),
                      "--db", str(repo / "regions.sqlite"), "--plan-only"])
    assert not (repo / "regions.sqlite").exists()
