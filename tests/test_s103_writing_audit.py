"""S103 写后校验与跨章承诺一致性（合成用例，含正反例）。

本模块只消费已发布事实台账与组稿章节块，不读真实资料、不做 OCR。
``confirmed`` 事实须全部证据 verified 才成承诺值；承诺数字无锚点、
工期/单位冲突、补遗旧值残留、覆盖缺项逐项定位并拦截；一般数字
（非承诺语气）只列待核不拦截。
"""

from __future__ import annotations

import pytest

import json

from tenderblueprint.evaluation.writing_audit import (
    WritingAuditError,
    audit_writing,
    build_writing_audit_report,
)


def _fact(fid, value, unit="", *, status="confirmed", evidences=("ev-1",),
          subject="", version=1):
    item = {
        "fact_id": fid, "value": value, "unit": unit, "status": status,
        "evidence_ids": list(evidences), "version": version,
    }
    if subject:
        item["subject"] = subject
    return item


def _ev(eid, *, review="verified", source="src-1"):
    return {
        "evidence_id": eid, "source_id": source,
        "review_status": review, "locator": {"page": 1},
        "excerpt": "合成摘录", "value": None,
    }


def _block(bid, chapter, text, *, facts=(), commitments=(), reqs=()):
    return {
        "block_id": bid, "chapter": chapter, "text": text,
        "chapter_id": chapter, "qualified_id": f"mod/{bid}",
        "fact_ids": list(facts), "commitment_fact_ids": list(commitments),
        "req_ids": list(reqs), "status": "draft",
    }


def _codes(report):
    return {i["code"] for i in report["issues"]}


def _ids(report, code):
    return [i for i in report["issues"] if i["code"] == code]


# ---------------------------------------------------------------------------
# 正例：承诺数字全部可溯、无冲突残留
# ---------------------------------------------------------------------------

def test_positive_all_confirmed_no_conflict():
    facts = [
        _fact("duration", 90, "日历天", subject="施工工期"),
        _fact("area", 300, "m2", subject="建筑面积"),
    ]
    evidences = [_ev("ev-1"), _ev("ev-2")]
    chapters = [
        _block("b1", "进度计划", "总工期承诺 90 日历天，里程碑按合同节点执行。",
               facts=("duration",), commitments=("duration",), reqs=("req-schedule",)),
        _block("b2", "施工部署", "建筑面积 300 m2，本期承诺 300 m2 施工范围。",
               facts=("area",), commitments=("area",), reqs=("req-scheme",)),
        _block("b3", "施工部署", "编制说明：本章为合成示例，第 3 节与附表另行说明。",
               reqs=("req-scheme",)),
    ]
    effective = {"requirements": [
        {"req_id": "req-schedule", "effective": True, "review_status": "verified"},
        {"req_id": "req-scheme", "effective": True, "review_status": "verified"},
    ]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is False, report["issues"]
    assert report["summary"]["confirmed_facts"] == 2
    assert _codes(report) <= {"general_number_unanchored"}, _codes(report)
    # 任意 P0/P1 均不得出现
    assert not any(i["priority"] in ("P0", "P1") for i in report["issues"])


def test_general_number_not_blocked_but_unanchored_commitment_blocked():
    facts = [_fact("duration", 90, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "总工期承诺 90 日历天。",
               facts=("duration",), commitments=("duration",), reqs=("r1",)),
        _block("b2", "附则", "本节说明见第 3 页附表，图表序号 2。",
               reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is False

    bad = [
        _block("b1", "进度计划", "总工期承诺 90 日历天。",
               facts=("duration",), commitments=("duration",), reqs=("r1",)),
        _block("b2", "进度计划", "本工程提前 12 天完工，承诺提前竣工。",
               reqs=("r1",)),
    ]
    report_bad = audit_writing(facts, bad, effective=effective, evidences=evidences)
    assert report_bad["blocking"] is True
    hits = _ids(report_bad, "unconfirmed_commitment")
    assert len(hits) == 1 and hits[0]["priority"] == "P0"
    assert hits[0]["block_id"] == "b2" and hits[0]["chapter_id"] == "进度计划"


# ---------------------------------------------------------------------------
# 反例：无来源数字、单位混用、工期自相矛盾、补遗旧值残留
# ---------------------------------------------------------------------------

def test_unit_misuse_conflict_located():
    facts = [
        _fact("area", 300, "m2", subject="建筑面积"),
        _fact("area_ha", 3, "公顷", subject="建筑面积"),
    ]
    evidences = [_ev("ev-1"), _ev("ev-2")]
    chapters = [
        _block("b1", "总体布置", "建筑面积承诺为 300 m2。",
               facts=("area",), commitments=("area",), reqs=("r1",)),
        _block("b2", "总体布置", "建筑面积为 3 公顷，其中承诺按 3 公顷申报。",
               facts=("area_ha",), commitments=("area_ha",), reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    assert "unit_conflict" in _codes(report)
    assert all(i["chapter_id"] == "总体布置" for i in _ids(report, "unit_conflict"))


def test_duration_self_contradiction_located():
    facts = [
        _fact("duration_a", 90, "日历天", subject="施工工期"),
        _fact("duration_b", 120, "日历天", subject="施工工期"),
    ]
    evidences = [_ev("ev-1"), _ev("ev-2")]
    chapters = [
        _block("b1", "进度计划", "合同工期承诺 90 日历天。",
               facts=("duration_a",), commitments=("duration_a",), reqs=("r1",)),
        _block("b2", "保障措施", "计划工期承诺 120 日历天，确保按期交付。",
               facts=("duration_b",), commitments=("duration_b",), reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    assert "commitment_conflict" in _codes(report)
    blocks = {i["block_id"] for i in _ids(report, "commitment_conflict")}
    assert {"b1", "b2"} <= blocks


def test_addendum_stale_value_residue_located():
    facts = [_fact("duration", 120, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "工期承诺 90 日历天，节点按 90 天倒排。",
               reqs=("r1",)),
    ]
    effective = {
        "requirements": [{"req_id": "r-new", "effective": True, "value": 120}],
        "history": [{"req_id": "r-old", "effective": False,
                     "text": "工期为 90 日历天", "locator": {"page": 3}}],
        "frozen": [],
    }
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    assert "stale_addendum_value" in _codes(report)
    hit = _ids(report, "stale_addendum_value")[0]
    assert hit["block_id"] == "b1"


def test_template_heading_hit_does_not_pass_coverage():
    # 只有标题命中、无实质响应块：覆盖缺项必须拦截，不得冒充通过。
    facts = [_fact("duration", 90, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "进度计划", reqs=()),
        _block("b2", "质量保证", "质量保证措施如下，详见后续章节。",
               reqs=("r2",)),
    ]
    effective = {"requirements": [
        {"req_id": "r1", "effective": True},
        {"req_id": "r2", "effective": True},
    ]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    assert "coverage_missing" in _codes(report)
    assert all(i["related_ids"] for i in _ids(report, "coverage_missing"))


def test_deleted_requirement_response_is_gap():
    facts = [_fact("duration", 90, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "工期承诺 90 日历天",
               facts=("duration",), commitments=("duration",), reqs=("r-del",)),
    ]
    effective = {
        "requirements": [{"req_id": "r1", "effective": True}],
        "history": [{"req_id": "r-del", "effective": False, "deleted": True}],
    }
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    assert "coverage_missing" in _codes(report)


def test_missing_anchor_needs_check_not_released():
    # 承诺数字无 fact_id 锚点 → 待核拦截，不放行。
    facts = [_fact("duration", 90, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "承诺工期为 88 日历天，提前完工。",
               reqs=("r1",)),
    ]
    # 正文数字与已确认台账不一致且无锚点
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    assert "unconfirmed_commitment" in _codes(report) or "commitment_conflict" in _codes(report)


def test_inferred_fact_used_as_commitment_blocked():
    facts = [_fact("duration", 90, "日历天", status="inferred", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "承诺工期为 90 日历天。",
               facts=("duration",), commitments=("duration",), reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    assert "unconfirmed_commitment" in _codes(report)
    assert report["summary"]["confirmed_facts"] == 0


def test_unverified_evidence_fact_not_confirmed():
    facts = [_fact("duration", 90, "日历天", evidences=("ev-bad",), subject="施工工期")]
    evidences = [_ev("ev-bad", review="pending_review")]
    chapters = [
        _block("b1", "进度计划", "承诺工期为 90 日历天。",
               facts=("duration",), commitments=("duration",), reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    assert "unconfirmed_commitment" in _codes(report)


def test_missing_fact_anchor_reference_is_prior_issue():
    facts = [_fact("duration", 90, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "节点承诺每 15 天检查一次。",
               facts=("ghost_fact",), commitments=("ghost_fact",), reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    assert "anchor_missing" in _codes(report)


def test_project_report_writes_audit_file(tmp_path):
    root = tmp_path / "proj"
    (root / "data").mkdir(parents=True)
    (root / "analysis").mkdir(parents=True)
    (root / "project-state.json").write_text(
        json.dumps({
            "schema_version": "1.0.0", "project_id": "s103-synthetic",
            "name": "合成项目", "status": "draft",
            "created_at": "2026-12-16T00:00:00Z", "updated_at": "2026-12-16T00:00:00Z",
            "tenderblueprint_version": "0.1.0", "stages": {},
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (root / "data" / "engineering_facts.json").write_text(json.dumps([
        {"fact_id": "duration", "value": 90, "unit": "日历天", "status": "confirmed",
         "evidence_ids": ["ev-1"], "subject": "施工工期"},
    ], ensure_ascii=False), encoding="utf-8")
    (root / "data" / "evidence.json").write_text(json.dumps([
        {"evidence_id": "ev-1", "source_id": "src-1", "review_status": "verified",
         "locator": {"page": 1}, "excerpt": "合成摘录"},
    ], ensure_ascii=False), encoding="utf-8")
    (root / "data" / "content_blocks.json").write_text(json.dumps([
        {"block_id": "b1", "chapter": "进度计划", "status": "draft",
         "fact_ids": ["duration"], "commitment_fact_ids": ["duration"],
         "requirement_ids": ["r1"], "body": "总工期承诺 90 日历天。",
         "text": "总工期承诺 90 日历天。"},
    ], ensure_ascii=False), encoding="utf-8")
    (root / "analysis" / "effective-requirements.json").write_text(json.dumps({
        "requirements": [{"req_id": "r1", "effective": True, "review_status": "verified"}],
        "frozen": [], "history": [],
    }, ensure_ascii=False), encoding="utf-8")
    report = build_writing_audit_report(root)
    assert report["blocking"] is False, report["issues"]
    assert (root / "analysis" / "writing-audit.json").is_file()
    # 来源登记未被改写
    facts_after = json.loads((root / "data" / "engineering_facts.json").read_text(encoding="utf-8"))
    assert facts_after[0]["value"] == 90


def test_workday_vs_calendar_same_number_conflict():
    # 复核探针：90 工作日与 90 日历天同数值不可判等，须拦截口径冲突。
    facts = [
        _fact("dur_w", 90, "工作日", subject="施工工期"),
        _fact("dur_c", 90, "日历天", subject="施工工期"),
    ]
    evidences = [_ev("ev-1"), _ev("ev-2")]
    chapters = [
        _block("b1", "进度计划", "工期承诺 90 工作日。",
               facts=("dur_w",), commitments=("dur_w",), reqs=("r1",)),
        _block("b2", "进度计划", "工期承诺 90 日历天。",
               facts=("dur_c",), commitments=("dur_c",), reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    assert "unit_conflict" in _codes(report), report["issues"]


def test_ununit_old_score_not_misfire_on_duration_number():
    # 复核探针：无单位旧分值 90 不得误杀正文 90 日历天（非分值语境）。
    facts = [_fact("duration", 120, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "本章工期 90 日历天说明如下，后续按新值执行。",
               reqs=("r1",)),
    ]
    effective = {
        "requirements": [{"req_id": "r-new", "effective": True}],
        "history": [{"req_id": "r-old-score", "effective": False, "score_value": 90}],
    }
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    # 90 日历天对新承诺 120 的文本别值冲突另计，但不应以无单位旧分值判残留拦截
    stale = _ids(report, "stale_addendum_value")
    assert all(i["priority"] == "P2" for i in stale), stale
    assert not any(i["priority"] == "P1" for i in stale)


def test_ununit_old_score_in_score_context_is_stale():
    facts = [_fact("duration", 120, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "评分说明", "本项满分 10 分，原方案得 10 分。",
               reqs=("r1",)),
    ]
    effective = {
        "requirements": [{"req_id": "r-new", "effective": True}],
        "history": [{"req_id": "r-old-score", "effective": False, "score_value": 10}],
    }
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert "stale_addendum_value" in _codes(report)
    assert _ids(report, "stale_addendum_value")[0]["priority"] == "P1"


def test_workday_same_domain_same_value_released():
    # 复验探针 R1d：工作日锚点同域同值正文应放行（正例口径）。
    facts = [_fact("dur_w", 90, "工作日", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "工期承诺 90 工作日，节点按工作日历倒排。",
               facts=("dur_w",), commitments=("dur_w",), reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is False, report["issues"]


def test_workday_same_domain_different_value_blocked():
    # 复验探针：工作日同域异值正文须拦截（同域异值不放行）。
    facts = [_fact("dur_w", 90, "工作日", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "工期承诺 95 工作日，节点按工作日历倒排。",
               facts=("dur_w",), commitments=("dur_w",), reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    assert "commitment_conflict" in _codes(report), report["issues"]


def test_unknown_unit_needs_check_not_blocking():
    # 复核回执 §二/三-2：未登记单位报 unknown_unit 待核，不拦截正例。
    facts = [_fact("area", 300, "平方丈", subject="建筑面积")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "总体布置", "建筑面积承诺 300 平方丈。",
               facts=("area",), commitments=("area",), reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(
        facts, chapters, effective=effective, evidences=evidences,
        units=[{"unit_id": "u-m2", "symbol": "m2", "aliases": ["平方米"]}],
    )
    assert report["blocking"] is False, report["issues"]
    assert any(i["code"] == "unknown_unit" for i in report["needs_check"]), report["needs_check"]


def test_project_report_binds_input_sha256(tmp_path):
    # 复核回执 §四：输入哈希绑定，输入变化后旧报告哈希失效可检出。
    root = tmp_path / "proj2"
    (root / "data").mkdir(parents=True)
    (root / "analysis").mkdir(parents=True)
    (root / "project-state.json").write_text(
        json.dumps({
            "schema_version": "1.0.0", "project_id": "s103-synthetic",
            "name": "合成项目", "status": "draft",
            "created_at": "2026-12-16T00:00:00Z", "updated_at": "2026-12-16T00:00:00Z",
            "tenderblueprint_version": "0.1.0", "stages": {},
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (root / "data" / "engineering_facts.json").write_text(json.dumps([
        {"fact_id": "duration", "value": 90, "unit": "日历天", "status": "confirmed",
         "evidence_ids": ["ev-1"], "subject": "施工工期"},
    ], ensure_ascii=False), encoding="utf-8")
    (root / "data" / "evidence.json").write_text(json.dumps([
        {"evidence_id": "ev-1", "source_id": "src-1", "review_status": "verified",
         "locator": {"page": 1}, "excerpt": "合成摘录"},
    ], ensure_ascii=False), encoding="utf-8")
    (root / "data" / "content_blocks.json").write_text(json.dumps([
        {"block_id": "b1", "chapter": "进度计划", "status": "draft",
         "fact_ids": ["duration"], "commitment_fact_ids": ["duration"],
         "requirement_ids": ["r1"], "body": "总工期承诺 90 日历天。",
         "text": "总工期承诺 90 日历天。"},
    ], ensure_ascii=False), encoding="utf-8")
    (root / "analysis" / "effective-requirements.json").write_text(json.dumps({
        "requirements": [{"req_id": "r1", "effective": True, "review_status": "verified"}],
        "frozen": [], "history": [],
    }, ensure_ascii=False), encoding="utf-8")
    report = build_writing_audit_report(root)
    hashes = report["input_sha256"]
    assert hashes["data/engineering_facts.json"] and len(hashes["data/engineering_facts.json"]) == 64
    assert hashes["analysis/effective-requirements.json"]
    # 输入字节变化后重读哈希应与旧报告不一致（旧报告失效可检出）
    (root / "data" / "engineering_facts.json").write_text(json.dumps([
        {"fact_id": "duration", "value": 91, "unit": "日历天", "status": "confirmed",
         "evidence_ids": ["ev-1"], "subject": "施工工期"},
    ], ensure_ascii=False), encoding="utf-8")
    report2 = build_writing_audit_report(root)
    assert report2["input_sha256"]["data/engineering_facts.json"] != hashes["data/engineering_facts.json"]


def test_h1_approx_vs_exact_needs_check_not_conflict():
    # H1：约数/舍入差异不直接判承诺冲突，入待核；精确异值仍拦截。
    facts = [_fact("duration", 90, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "工期承诺约 90 日历天。",
               facts=("duration",), commitments=("duration",), reqs=("r1",)),
        _block("b2", "进度计划", "计划工期 89.5 日历天，含接口缓冲说明。",
               reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    # 约数（约/r约）与 89.5 差异只入待核，不升级为 P0 冲突（承接口径）
    assert not any(i["code"] == "commitment_conflict" and i["priority"] == "P0"
                   for i in report["issues"]), report["issues"]


def test_h2_dangling_fact_ref_is_p1():
    # H2：块 fact_ids 指向不存在 fact 须报悬挂引用并拦截，不静默跳过。
    # 无 commitment_fact_ids 时 fact_ids 即承诺锚点，记 P0 定位；
    # 仅一般引用（显式 commitment 另有锚点时）记 P1。
    facts = [_fact("duration", 90, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "节点检查每 15 天开展一次。",
               facts=("ghost_fact",), reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    hits = _ids(report, "anchor_missing")
    assert hits and all(i["priority"] in ("P0", "P1") for i in hits), report["issues"]
    assert any(i["block_id"] == "b1" for i in hits)


def test_h3_stale_history_mention_not_misfire_but_current_commitment_blocked():
    # H3：历史沿革提及旧值不判残留拦截；同块现行承诺旧值必拦。
    facts = [_fact("duration", 120, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    effective = {
        "requirements": [{"req_id": "r-new", "effective": True}],
        "history": [{"req_id": "r-old", "effective": False,
                     "text": "工期为 90 日历天", "locator": {"page": 3}}],
    }
    hist = [
        _block("b1", "沿革说明", "补遗前工期为 90 日历天，现行工期以新版为准。",
               reqs=("r-new",)),
    ]
    report_hist = audit_writing(facts, hist, effective=effective, evidences=evidences)
    stale_hist = _ids(report_hist, "stale_addendum_value")
    assert all(i["priority"] == "P2" for i in stale_hist), stale_hist

    cur = [
        _block("b1", "进度计划", "工期承诺 90 日历天，节点按 90 天倒排。",
               reqs=("r-new",)),
    ]
    report_cur = audit_writing(facts, cur, effective=effective, evidences=evidences)
    assert report_cur["blocking"] is True
    assert _ids(report_cur, "stale_addendum_value")[0]["priority"] == "P1"


def test_h4_empty_block_not_coverage():
    # H4：空正文/仅标题块不得算响应，报覆盖缺项。
    facts = [_fact("duration", 90, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "进度计划", reqs=("r1",)),
        _block("b2", "进度计划", "", reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert "coverage_missing" in _codes(report), report["issues"]


def test_h5_deleted_req_reference_located():
    # H5：块指向已删除/被替代要求须定位拦截，不因章节名命中放行。
    facts = [_fact("duration", 90, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "工期承诺 90 日历天，节点按合同要求执行。",
               facts=("duration",), commitments=("duration",), reqs=("r-del",)),
    ]
    effective = {
        "requirements": [{"req_id": "r1", "effective": True}],
        "history": [{"req_id": "r-del", "effective": False, "deleted": True}],
    }
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    hits = _ids(report, "coverage_missing")
    assert any(i.get("req_id") == "r-del" and i.get("block_id") == "b1" for i in hits), hits


def test_review_status_domains_not_mixed():
    # 字段事实：证据 needs_check 不算 verified；契约 expired 不算有效响应来源。
    facts = [_fact("duration", 90, "日历天", evidences=("ev-nc",), subject="施工工期")]
    evidences = [_ev("ev-nc", review="needs_check")]
    chapters = [
        _block("b1", "进度计划", "承诺工期为 90 日历天。",
               facts=("duration",), commitments=("duration",), reqs=("r1",)),
    ]
    effective = {"requirements": [
        {"req_id": "r1", "effective": True, "review_status": "verified"},
        {"req_id": "r-exp", "effective": True, "review_status": "expired"},
    ]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is True
    assert "unconfirmed_commitment" in _codes(report)


def test_empty_evidence_fact_not_confirmed():
    # 问题(1)修正一：confirmed 但 evidence_ids 为空不得进 anchors/承诺值。
    facts = [_fact("duration", 90, "日历天", evidences=(), subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "承诺工期为 90 日历天。",
               facts=("duration",), commitments=("duration",), reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert "duration" not in report["confirmed_values"]
    assert "unconfirmed_commitment" in _codes(report)


def test_expired_and_needs_check_not_confirmed():
    # 问题(1)修正三：expired(契约)/needs_check(证据) 均不算 verified。
    facts = [_fact("duration", 90, "日历天", evidences=("ev-exp",), subject="施工工期")]
    evidences = [_ev("ev-exp", review="needs_check")]
    chapters = [
        _block("b1", "进度计划", "承诺工期为 90 日历天。",
               facts=("duration",), commitments=("duration",), reqs=("r1",)),
    ]
    effective = {"requirements": [
        {"req_id": "r1", "effective": True, "review_status": "expired"},
    ]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert "duration" not in report["confirmed_values"]


def test_reference_number_not_misfire():
    # 问题(2)三档：引用性数字（按招标文件/规范）不要求 fact 锚点，不误拦。
    facts = [_fact("duration", 90, "日历天", subject="施工工期")]
    evidences = [_ev("ev-1")]
    chapters = [
        _block("b1", "进度计划", "总工期承诺 90 日历天。",
               facts=("duration",), commitments=("duration",), reqs=("r1",)),
        _block("b2", "编制说明", "按招标文件要求，投标有效期为 90 天，详见规范附录。",
               reqs=("r1",)),
    ]
    effective = {"requirements": [{"req_id": "r1", "effective": True}]}
    report = audit_writing(facts, chapters, effective=effective, evidences=evidences)
    assert report["blocking"] is False, report["issues"]


def test_invalid_inputs_raise():
    with pytest.raises(WritingAuditError):
        audit_writing("not-a-list", [], effective={})
    with pytest.raises(WritingAuditError):
        audit_writing([], "not-a-list", effective={})
    with pytest.raises(WritingAuditError):
        audit_writing([{"fact_id": "x"}], [], effective={})
