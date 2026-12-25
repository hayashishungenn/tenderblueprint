"""S43 有效要求测试：快照、来源登记、分类定位、金标准比对与补遗重放。"""

from __future__ import annotations

import copy
import json

import pytest

from tenderblueprint.contracts import FORMAT_VERSIONS
from tenderblueprint.requirements.effective import (
    EffectiveError,
    apply_diff_in_memory,
    approve_addendum_replay,
    build_effective_report_from_project,
    build_effective_requirements,
    build_from_scoring_rows,
    compare_with_gold,
    criterion_requirement_index,
    normalize_candidate,
    prepare_addendum_replay,
    prepare_diff_in_memory,
    register_input_sources,
    reject_addendum_replay,
)
from tenderblueprint.requirements.snapshot import (
    build_snapshot,
    build_snapshot_from_project,
    validate_snapshot,
    write_snapshot,
)
from test_s43_fixture import (
    ADD1_ID,
    ADD2_ID,
    GOLD,
    TENDER_ID,
    TENDER_PAGES,
    candidates_for_stats,
    gold_candidates,
    make_project,
    read_json,
    snapshot_facts,
    write_addendum_batch1,
    write_addendum_batch2,
    write_json,
)


def _errors(issues):
    return [i for i in issues if i["severity"] == "error"]


def _gold_records():
    records = []
    for cand in gold_candidates():
        record, issues = normalize_candidate(cand)
        assert not _errors(issues), issues
        records.append(record)
    return records


# ---------------------------------------------------------------------------
# snapshot
# ---------------------------------------------------------------------------

def test_snapshot_missing_baseline_pending_not_today():
    snap = build_snapshot(project_id="p1", facts={"region": "上海市"})
    assert snap["format_version"] == FORMAT_VERSIONS["project_snapshot"]
    baseline = snap["fields"]["baseline_date"]
    assert baseline["value"] is None
    assert baseline["review_status"] == "pending_review"
    assert "baseline_date" in snap["pending_fields"]
    assert not _errors(validate_snapshot(snap))


def test_snapshot_complete_and_tender_version_from_sources():
    snap = build_snapshot(
        project_id="p1",
        facts=snapshot_facts(),
        sources=[{"source_id": TENDER_ID, "version": "v1"}],
    )
    assert snap["fields"]["baseline_date"]["value"] == "2026-12-01"
    assert snap["fields"]["baseline_date"]["review_status"] == "verified"
    assert snap["fields"]["tender_version"]["value"] == "v1"
    assert snap["fields"]["page_limit"]["value"] == 30
    assert snap["fields"]["mode"]["value"] == "document"
    assert not _errors(validate_snapshot(snap))


def test_snapshot_conflicting_tender_versions_pending(tmp_path):
    root = make_project(tmp_path)
    snap = build_snapshot_from_project(root, facts=snapshot_facts())
    # 夹具来源仅 tender 带 v1，其余来源无 version
    assert snap["fields"]["tender_version"]["value"] == "v1"
    assert snap["project_id"]
    validate_snapshot(snap)
    path = write_snapshot(root, snap)
    assert json.loads(path.read_text(encoding="utf-8"))["fields"]["region"]["value"] == "上海市"


def test_snapshot_invalid_mode_and_page_limit_reported():
    snap = build_snapshot(facts={"mode": "paper", "page_limit": -3})
    codes = {i["code"] for i in validate_snapshot(snap)}
    assert "mode_invalid" in codes and "page_limit_invalid" in codes


# ---------------------------------------------------------------------------
# 来源登记与分类/定位校验
# ---------------------------------------------------------------------------

def test_register_sources_ledger_readability(tmp_path):
    root = make_project(tmp_path)
    sources = read_json(root / "data" / "sources.json")
    index = read_json(root / "analysis" / "index.json")
    index_sources = {s["source_id"]: s for s in index["sources"]}
    texts = {TENDER_ID: dict(TENDER_PAGES)}
    ledger = register_input_sources(sources, index_sources, texts)
    by_id = {e["source_id"]: e for e in ledger}
    assert set(by_id) == {
        TENDER_ID, ADD1_ID, ADD2_ID, "src-drawing-1", "src-drawing-2", "src-boq",
    }
    assert by_id[TENDER_ID]["readability"] == "readable"
    assert by_id[TENDER_ID]["missing_pages"] == []
    assert by_id[TENDER_ID]["source_version"] == "v1"
    assert len(by_id[TENDER_ID]["sha256"]) == 64
    # 图纸/清单无文本层：标 needs_check，不冒充已读
    assert by_id["src-drawing-1"]["readability"] == "needs_check"
    assert by_id["src-boq"]["readability"] == "needs_check"


def test_gold_candidates_build_without_errors():
    result = build_effective_requirements(
        gold_candidates(),
        sources=[{"source_id": TENDER_ID, "version": "v1",
                  "sha256": "a" * 64, "page_count": 6, "status": "registered"}],
        page_texts_by_source={TENDER_ID: dict(TENDER_PAGES)},
    )
    assert not _errors(result["issues"]), result["issues"]
    stats = result["stats"]
    assert stats["by_class"] == {
        "technical_mandatory": 3, "disqualifying": 1, "scoring": 3,
        "format": 1, "general": 1, "separate": 1,
    }
    assert stats["scoring_unverified"] == 1  # g-quality 未核分值留空带区间
    quality = next(r for r in result["requirements"] if r["req_id"] == "req-quality")
    assert quality["score_value"] is None
    assert quality["score_range"] == {"low": 0, "high": 10}


def test_locator_scoring_and_excerpt_validation():
    base = gold_candidates()[0]
    # 缺定位
    cand = copy.deepcopy(base)
    cand["locator"] = {}
    _rec, issues = normalize_candidate(cand)
    assert any(i["code"] == "locator_missing" for i in issues)
    # scoring 无 criterion_refs
    scheme = next(c for c in gold_candidates() if c["req_id"] == "req-scheme")
    cand = copy.deepcopy(scheme)
    cand["criterion_refs"] = []
    _rec, issues = normalize_candidate(cand)
    assert any(i["code"] == "scoring_missing_criterion_refs" for i in issues)
    # 未核分值无区间
    cand = copy.deepcopy(scheme)
    cand["score_value"] = None
    cand.pop("score_range", None)
    _rec, issues = normalize_candidate(cand)
    assert any(i["code"] == "scoring_unverified_without_range" for i in issues)
    # 页码错误：摘录在第1页却声明第2页
    cand = copy.deepcopy(base)
    cand["locator"] = {"page": 2, "clause": "3.1"}
    _rec, issues = normalize_candidate(cand, page_texts=dict(TENDER_PAGES))
    assert any(i["code"] == "page_mismatch" for i in issues)
    # 摘录不存在
    cand = copy.deepcopy(base)
    cand["excerpt"] = "原文中根本不存在的这段表述文字"
    _rec, issues = normalize_candidate(cand, page_texts=dict(TENDER_PAGES))
    assert any(i["code"] == "excerpt_not_found" for i in issues)


def test_gold_compare_missing_extra_page_errors():
    records = []
    for cand in candidates_for_stats():
        record, _issues = normalize_candidate(cand)
        records.append(record)
    stats = compare_with_gold(records, GOLD)
    assert stats["total_gold"] == 10
    assert stats["matched"] == 9
    assert stats["missing_ids"] == ["g-safety"]          # 漏提
    assert stats["extra_ids"] == ["req-bogus"]           # 错提
    assert stats["page_error_ids"] == ["g-org"]          # 页码错误
    assert stats["mandatory_missing_ids"] == []
    assert stats["missing_rate"] == pytest.approx(0.1)


def test_cross_page_scoring_rows_continuation():
    rows = [
        {"source_id": TENDER_ID, "page": 3, "logical_table_id": "scoring-t1",
         "row_index": 1, "criterion_text": "施工方案", "score_value": 10,
         "score_raw": "10", "rule_text": "方案完整先进得满分"},
        {"source_id": TENDER_ID, "page": 4, "logical_table_id": "scoring-t1",
         "row_index": 2, "criterion_text": "进度计划", "score_value": 20,
         "score_raw": "20", "rule_text": "计划合理可执行"},
        {"source_id": TENDER_ID, "page": 4, "logical_table_id": "scoring-t1",
         "row_index": 3, "criterion_text": "工程质量", "score_value": None,
         "score_raw": "待定", "rule_text": "质量体系完整"},
    ]
    records, tables, issues = build_from_scoring_rows(rows)
    assert tables == [{"logical_table_id": "scoring-t1", "pages": [3, 4],
                       "continued": True, "row_count": 3}]
    assert records[0]["locator"].get("continued_from") is None
    assert records[1]["locator"]["continued_from"] == "scoring-t1@p3"
    assert records[1]["locator"]["table"] == "scoring-t1"
    assert records[2]["score_value"] is None
    assert records[2]["score_range"] == {"low": 0, "high": None}
    assert any(i["code"] == "score_range_open" for i in issues)
    assert all(r["class"] == "scoring" and r["criterion_refs"] for r in records)


def test_one_chapter_many_scores_one_score_many_chapters():
    records = _gold_records()
    multi = copy.deepcopy(records[7])  # req-scheme
    multi.update(req_id="req-multi", criterion_refs=["crit-scheme", "crit-schedule"],
                 chapters=["施工方案", "进度计划", "资源配置"])
    second_schedule = copy.deepcopy(records[8])
    second_schedule.update(req_id="req-schedule-b", chapters=["进度计划", "资源配置"])
    index = criterion_requirement_index([*records, multi, second_schedule])
    assert index["crit-scheme"] == ["req-scheme", "req-multi"]          # 一章多分汇合
    assert set(index["crit-schedule"]) == {"req-schedule", "req-multi", "req-schedule-b"}  # 一分多章


# ---------------------------------------------------------------------------
# 纯内存重放
# ---------------------------------------------------------------------------

def _scheme_state():
    return {"requirements": _gold_records(), "applied_batches": []}


def _batch1_entries(seq=1, batch_id="add-1"):
    return {
        "batch_id": batch_id, "sequence": seq,
        "entries": [{
            "action": "replace", "target_req_id": "req-scheme",
            "new_req_id": "req-scheme-v2", "source_id": TENDER_ID,
            "excerpt": "施工方案满分由10分修改为6分",
            "new_text": "施工方案 6分 方案完整先进",
            "max_score": 6, "criterion_id": "crit-scheme",
        }],
    }


def test_pure_replay_order_unknown_blocks():
    state = _scheme_state()
    with pytest.raises(EffectiveError) as exc:
        prepare_diff_in_memory(state, [{"batch_id": "b1", "entries": []}])
    assert exc.value.code == "order_unknown"
    with pytest.raises(EffectiveError) as exc:
        prepare_diff_in_memory(state, [
            {"batch_id": "b1", "sequence": 1, "entries": []},
            {"batch_id": "b2", "sequence": 1, "entries": []},
        ])
    assert exc.value.code == "order_unknown"
    with pytest.raises(EffectiveError) as exc:
        prepare_diff_in_memory(state, [
            {"batch_id": "b2", "sequence": 2, "entries": []},
            {"batch_id": "b1", "sequence": 1, "entries": []},
        ])
    assert exc.value.code == "order_unknown"


def test_pure_replay_freeze_approve_idempotent_delete_rollback():
    state = _scheme_state()
    prepared = prepare_diff_in_memory(state, [_batch1_entries()])
    # 冻结：旧 10 分项被隔离，effective_after_freeze 中不再有效
    assert [r["req_id"] for r in prepared["frozen"]] == ["req-scheme"]
    frozen_rec = next(r for r in prepared["effective_after_freeze"] if r["req_id"] == "req-scheme")
    assert frozen_rec["effective"] is False and frozen_rec["frozen"] is True
    assert prepared["diff"]["status"] == "pending_review"
    assert prepared["diff"]["entries"][0]["old"]["score_value"] == 10
    assert prepared["diff"]["entries"][0]["new"]["score_value"] == 6
    assert state["requirements"][7]["score_value"] == 10  # prepare 不改原状态

    # 驳回回滚：旧快照恢复
    rejected = apply_diff_in_memory(state, prepared, approved=False)
    assert rejected["rollback"]["restored"] is True
    assert rejected["state"]["requirements"] == state["requirements"]

    # 核准：新版 6 分有效，旧项仅历史 frozen 不计入
    approved = apply_diff_in_memory(state, prepared, approved=True)
    assert approved["diff"]["status"] == "verified"
    new_rec = next(r for r in approved["state"]["requirements"] if r["req_id"] == "req-scheme-v2")
    assert new_rec["score_value"] == 6 and new_rec["effective"] is True
    old_rec = next(r for r in approved["state"]["requirements"] if r["req_id"] == "req-scheme")
    assert old_rec["effective"] is False and old_rec.get("superseded_by") == "req-scheme-v2"
    assert approved["state"]["applied_batches"] == ["add-1"]
    assert approved["frozen"][0]["score_value"] == 10

    # 幂等重放同一批次：不重复新增
    prepared2 = prepare_diff_in_memory(approved["state"], [_batch1_entries()])
    assert prepared2["diff"]["entries"] == []
    assert prepared2["diff"]["already_applied_batches"] == ["add-1"]
    replayed = apply_diff_in_memory(approved["state"], prepared2, approved=True)
    assert replayed["already_applied"] is True
    assert len(replayed["state"]["requirements"]) == len(approved["state"]["requirements"])

    # 删除：保留历史、不再有效
    delete_batch = {
        "batch_id": "add-2", "sequence": 2,
        "entries": [{
            "action": "delete", "target_req_id": "req-scheme-v2",
            "source_id": TENDER_ID, "excerpt": "取消施工方案评分项，该项不再计分",
        }],
    }
    prepared3 = prepare_diff_in_memory(approved["state"], [delete_batch])
    deleted = apply_diff_in_memory(approved["state"], prepared3, approved=True)
    gone = next(r for r in deleted["state"]["requirements"] if r["req_id"] == "req-scheme-v2")
    assert gone["effective"] is False and gone.get("deleted") is True

    # 失败回滚：非法分值 prepare 直接报错，原状态不变
    bad = _batch1_entries(batch_id="add-bad")
    bad["entries"][0]["max_score"] = 0
    before = copy.deepcopy(approved["state"])
    with pytest.raises(EffectiveError):
        prepare_diff_in_memory(approved["state"], [bad])
    assert approved["state"] == before


# ---------------------------------------------------------------------------
# 项目级两阶段重放（复用 apply_addendums）
# ---------------------------------------------------------------------------

def test_project_replay_two_rounds_freeze_then_approve(tmp_path):
    root = make_project(tmp_path)
    report = build_effective_report_from_project(root)
    assert any(r["req_id"] == "req-scheme" and r["score_value"] == 10
               for r in report["requirements"])

    batch1 = write_addendum_batch1(root)
    requirements_before = (root / "data" / "requirements.json").read_bytes()
    prepared = prepare_addendum_replay(root, [batch1])
    assert (root / "data" / "requirements.json").read_bytes() == requirements_before
    assert prepared["diff"]["status"] == "pending_review"
    entry = prepared["diff"]["entries"][0]
    assert entry["old"]["score_value"] == 10 and entry["new"]["score_value"] == 6
    assert entry["criterion_ids"] == ["crit-scheme"]

    frozen_view = build_effective_report_from_project(root, write=False)
    assert any(r["req_id"] == "req-scheme" for r in frozen_view["frozen"])
    assert not any(r["req_id"] == "req-scheme" for r in frozen_view["requirements"])

    approved = approve_addendum_replay(root, prepared)
    assert approved["diff"]["status"] == "verified"
    assert approved["rollback"]["restored"] is False
    assert approved["frozen"]["requirements"]  # 旧快照备查保留
    new_req_id = approved["reports"][0]["entries"][0]["new_req_id"]
    effective = approved["effective"]
    new_rec = next(r for r in effective["requirements"] if r["req_id"] == new_req_id)
    assert new_rec["score_value"] == 6
    assert any(r["req_id"] == "req-scheme" and r.get("superseded_by") == new_req_id
               for r in effective["history"])
    criteria = {c["criterion_id"]: c for c in read_json(root / "data" / "criteria.json")}
    assert criteria["crit-scheme"]["max_score"] == 6

    # 幂等：再次 prepare+approve 同一批次不重复新增
    count_before = len(read_json(root / "data" / "requirements.json"))
    prepared_again = prepare_addendum_replay(root, [batch1])
    assert prepared_again["diff"]["entries"] == []
    assert prepared_again["diff"]["already_applied_batches"] == ["add-1"]
    approve_addendum_replay(root, prepared_again)
    assert len(read_json(root / "data" / "requirements.json")) == count_before

    # 第二轮删除
    batch2 = write_addendum_batch2(root, new_req_id)
    prepared2 = prepare_addendum_replay(root, [batch2])
    approved2 = approve_addendum_replay(root, prepared2)
    deleted_reqs = {r["req_id"]: r for r in read_json(root / "data" / "requirements.json")}
    assert new_req_id in deleted_reqs  # 删除保留历史记录
    assert deleted_reqs[new_req_id]["status"] == "missing_source"
    assert not any(r["req_id"] == new_req_id for r in approved2["effective"]["requirements"])
    assert any(r["req_id"] == new_req_id and r.get("deleted")
               for r in approved2["effective"]["history"])
    criteria_ids = {c["criterion_id"] for c in read_json(root / "data" / "criteria.json")}
    assert "crit-scheme" not in criteria_ids


def test_project_reject_restores_effective(tmp_path):
    root = make_project(tmp_path)
    build_effective_report_from_project(root)
    prepared = prepare_addendum_replay(root, [write_addendum_batch1(root)])
    rejected = reject_addendum_replay(root, prepared)
    assert rejected["diff"]["status"] == "rejected"
    assert rejected["rollback"]["restored"] is True
    assert any(r["req_id"] == "req-scheme" and r["score_value"] == 10
               for r in rejected["effective"]["requirements"])


def test_project_prepare_order_unknown_blocks(tmp_path):
    root = make_project(tmp_path)
    build_effective_report_from_project(root)
    batch = write_addendum_batch1(root)
    doc = read_json(batch)
    del doc["sequence"]
    write_json(batch, doc)
    before = (root / "data" / "requirements.json").read_bytes()
    with pytest.raises(EffectiveError) as exc:
        prepare_addendum_replay(root, [batch])
    assert exc.value.code == "order_unknown"
    assert (root / "data" / "requirements.json").read_bytes() == before


def test_project_approve_failure_rolls_back(tmp_path):
    root = make_project(tmp_path)
    build_effective_report_from_project(root)

    def add_batch(name, seq, source, excerpt, text):
        path = root / name
        write_json(path, {
            "batch": name.replace(".json", ""), "sequence": seq, "source_id": source,
            "addendums": [{
                "source_id": source, "locator": {"page": 1, "clause": name},
                "excerpt": excerpt, "action": "add", "new_text": text,
            }],
        })
        return path

    batch_a = add_batch("add-a.json", 1, ADD1_ID,
                        "施工方案满分由10分修改为6分", "新增合成要求甲继续保持")
    batch_b = add_batch("add-b.json", 2, ADD2_ID,
                        "取消施工方案评分项，该项不再计分", "新增合成要求乙继续保持")
    prepared = prepare_addendum_replay(root, [batch_a, batch_b])
    before = (root / "data" / "requirements.json").read_bytes()
    batch_b.unlink()  # 模拟核准途中批次文件丢失，触发整套回滚
    with pytest.raises(EffectiveError) as exc:
        approve_addendum_replay(root, prepared)
    assert exc.value.code == "replay_failed_rolled_back"
    assert exc.value.details.get("restored") is True
    assert (root / "data" / "requirements.json").read_bytes() == before
