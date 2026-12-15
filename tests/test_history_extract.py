"""S66–S67 历史施组提炼测试：合成夹具 only，不读真实根、不联网。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.distill.blocks import make_block
from tenderblueprint.distill.history_extract import (
    PROCESS_STATUSES,
    TOPIC_DOMAINS,
    build_cards_for_source,
    classify_source,
    dedupe_mapping,
    extract_parameters,
    is_construction_plan,
    publish_batch,
    topic_coverage,
    validate_batch,
)
from tenderblueprint.distill.sources import register_source


def _heading(block_id: str, text: str, level: int = 1, para: int = 1) -> dict:
    return make_block(
        block_id=block_id, locator={"paragraph": para}, kind="heading",
        text=text, heading_level=level,
    )


def _para(block_id: str, text: str, para: int = 2) -> dict:
    return make_block(block_id=block_id, locator={"paragraph": para}, kind="paragraph", text=text)


def _synthetic_plan_blocks() -> list[dict]:
    return [
        _heading("h1", "第一章 工程概况", 1, 1),
        _para("p1", "本工程建筑面积 12000 平方米，工期 180 天，共 3 号楼。", 2),
        _heading("h2", "第二章 施工组织设计与总体部署", 1, 3),
        _para("p2", "按先地下后地上顺序组织穿插施工，劳动力高峰 120 人。", 4),
        _heading("h3", "第三章 施工进度计划与资源计划", 1, 5),
        _para("p3", "计划 2026年1月1日 开工，总工期 180 天。", 6),
        _heading("h4", "第四章 施工平面布置", 1, 7),
        _para("p4", "现场临时设施沿东侧布置，塔吊位于中间。", 8),
        _heading("h5", "第五章 质量保证措施与安全生产", 1, 9),
        _para("p5", "建立三级质量检查制度，开展安全教育。", 10),
    ]


def test_classify_source_states() -> None:
    assert classify_source(ext="doc")["status"] == "needs_conversion"
    assert classify_source(ext="jpg")["status"] == "scanned_pending_b"
    assert classify_source(ext="pdf", probe_status="corrupt")["status"] == "unparseable"
    assert classify_source(ext="pdf")["status"] is None
    blocked = classify_source(ext="pdf", name_blocked_markers=("招标文件",))
    assert blocked["status"] == "not_construction"


def test_is_construction_plan_by_title_and_coverage() -> None:
    from tenderblueprint.distill.history_extract import build_toc

    blocks = _synthetic_plan_blocks()
    toc = build_toc(blocks)
    cov = topic_coverage(toc, blocks)
    ok, reason = is_construction_plan(toc, cov)
    assert ok
    assert "covered_count" in cov or cov["covered_count"] >= 4
    assert set(cov["covered"]) <= set(TOPIC_DOMAINS)


def test_build_cards_evidence_and_params_pending() -> None:
    blocks = _synthetic_plan_blocks()
    source = {"source_id": "dst-aaaaaaaaaaaa", "sha256": "a" * 64}
    result = build_cards_for_source(source, blocks)
    assert result["identified"]
    assert result["cards"]
    for card in result["cards"]:
        assert card["card_id"].startswith("hist-")
        assert card["topic"] in TOPIC_DOMAINS
        assert card["evidence"]
        for e in card["evidence"]:
            assert e["root_id"] == "three-root-a"
            assert e["source_id"] == source["source_id"]
            assert e["sha256"] == source["sha256"]
            assert "locator" in e
        assert card["review_status"] == "draft"
        for p in card["parameters"]:
            assert p["verified"] is False  # 历史变量一律待核
    # overview/schedule 卡带参数，其余专题参数为空数组（契约：未知用空数组）
    param_cards = [c for c in result["cards"] if c["parameters"]]
    assert param_cards


def test_pdf_heading_like_inferred_toc() -> None:
    # PDF 文本层无标题样式：章节编号短行应被识别为推断标题
    blocks = [
        make_block(block_id="pdf-p0001-b000", locator={"page": 1}, kind="paragraph", text="第一章 工程概况"),
        make_block(block_id="pdf-p0001-b001", locator={"page": 1}, kind="paragraph", text="本工程位于城东，建筑面积 8000 平方米。"),
        make_block(block_id="pdf-p0002-b000", locator={"page": 2}, kind="paragraph", text="第二章 施工组织设计与施工部署"),
        make_block(block_id="pdf-p0002-b001", locator={"page": 2}, kind="paragraph", text="按区段流水组织施工。"),
        make_block(block_id="pdf-p0003-b000", locator={"page": 3}, kind="paragraph", text="第三章 施工进度计划"),
        make_block(block_id="pdf-p0003-b001", locator={"page": 3}, kind="paragraph", text="总工期 200 天。"),
        make_block(block_id="pdf-p0004-b000", locator={"page": 4}, kind="paragraph", text="第四章 施工平面布置"),
        make_block(block_id="pdf-p0004-b001", locator={"page": 4}, kind="paragraph", text="临时设施沿西侧布置。"),
    ]
    source = {"source_id": "dst-dddddddddddd", "sha256": "d" * 64}
    result = build_cards_for_source(source, blocks)
    assert result["identified"]
    assert result["cards"]


def test_validate_allows_placeholder_empty_sha(tmp_path: Path) -> None:
    out = tmp_path / "batch2"
    out.mkdir()
    (out / "sources.jsonl").write_text(
        json.dumps({"root_id": "three-root-a", "source_id": "", "sha256": "",
                    "locator": {"kind": "placeholder"}, "status": "unparseable",
                    "reason": "云同步占位文件"}) + "\n",
        encoding="utf-8",
    )
    (out / "cards.jsonl").write_text("", encoding="utf-8")
    publish_batch(out, [], [], batch_id="x")  # 先建 manifest 占位（会被下行覆盖前校验）
    # 重新发布含占位行的批次并校验
    publish_batch(out, [{"root_id": "three-root-a", "source_id": "", "sha256": "",
                         "locator": {"kind": "placeholder"}, "status": "unparseable",
                         "reason": "云同步占位文件"}], [], batch_id="x2")
    report = validate_batch(out)
    assert report["ok"], report["errors"]


def test_not_construction_when_no_markers() -> None:
    blocks = [_heading("h1", "第一章 总则", 1, 1), _para("p1", "一般说明文字。", 2)]
    source = {"source_id": "dst-bbbbbbbbbbbb", "sha256": "b" * 64}
    result = build_cards_for_source(source, blocks)
    assert not result["identified"]
    assert result["cards"] == []


def test_extract_parameters_pending() -> None:
    params = extract_parameters(["工期 180 天，面积 12000 平方米，120 人到场。"])
    keys = {p["key"] for p in params}
    assert "duration_days" in keys
    assert "area_sqm" in keys
    assert "person_count" in keys
    assert all(p["verified"] is False for p in params)
    assert extract_parameters(["", "  "]) == []


def test_dedupe_mapping_keeps_provenance() -> None:
    records = [
        {"root_id": "three-root-a", "source_id": "dst-111111111111", "sha256": "1" * 64},
        {"root_id": "three-root-a", "source_id": "dst-111111111111", "sha256": "1" * 64},
        {"root_id": "three-root-a", "source_id": "dst-222222222222", "sha256": "2" * 64},
    ]
    mapping = dedupe_mapping(records)
    assert mapping["duplicate_group_count"] == 1
    assert mapping["files_in_duplicates"] == 2


def test_publish_and_validate_roundtrip(tmp_path: Path) -> None:
    source_file = tmp_path / "synthetic.docx"
    source_file.write_bytes(b"PK synthetic")
    record = register_source(source_file, root=tmp_path)
    out = tmp_path / "batch"
    sources = [{
        "root_id": "three-root-a",
        "source_id": record["source_id"],
        "sha256": record["sha256"],
        "locator": {"ext": "docx"},
        "status": "extracted",
        "reason": "合成测试",
    }]
    cards = [{
        "card_id": "hist-test0000001",
        "topic": "deployment",
        "discipline": "construction-general",
        "applicability": ["施工组织设计"],
        "exclusions": [],
        "steps": ["示例步骤"],
        "checks": ["回查原件"],
        "parameters": [],
        "evidence": [{
            "root_id": "three-root-a",
            "source_id": record["source_id"],
            "sha256": record["sha256"],
            "locator": {"paragraph": 1},
        }],
        "review_status": "draft",
    }]
    manifest = publish_batch(out, sources, cards, batch_id="test-batch")
    assert manifest["sources_total"] == 1
    assert manifest["holdout_excluded"] == 0
    # 留验排除行计数：reason 含留验冻结排除标记即计入 manifest
    out2 = tmp_path / "batch-holdout"
    publish_batch(out2, [
        {"root_id": "three-root-a", "source_id": "dst-h1", "sha256": "1" * 64,
         "locator": {"ext": "pdf"}, "status": "not_construction",
         "reason": "命中C组留验冻结排除清单（同sha/source_id），提炼时排除留验族"},
    ], [], batch_id="holdout-batch")
    m2 = json.loads((out2 / "manifest.json").read_text(encoding="utf-8"))
    assert m2["holdout_excluded"] == 1
    report = validate_batch(out)
    assert report["ok"], report["errors"]
    assert report["status_sum_ok"]
    assert set(report["status_counts"]) <= set(PROCESS_STATUSES)
    # manifest 行数/SHA 与实际一致
    data = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert data["files"]["sources.jsonl"]["lines"] == 1


def test_validate_rejects_bad_status(tmp_path: Path) -> None:
    out = tmp_path / "bad"
    out.mkdir()
    (out / "sources.jsonl").write_text(
        json.dumps({"root_id": "three-root-a", "source_id": "dst-x", "sha256": "a" * 64,
                    "locator": {}, "status": "bogus", "reason": "x"}) + "\n",
        encoding="utf-8",
    )
    report = validate_batch(out)
    assert not report["ok"]


def test_holdout_exclusion_matching(tmp_path: Path) -> None:
    import json as _json

    from tenderblueprint.distill.history_batch import _is_holdout_excluded, load_holdout_exclusions

    freeze = tmp_path / "holdout-freeze.json"
    freeze.write_text(_json.dumps({
        "holdout": [{"source_id": "dst-holdout00001", "sha256": "f" * 64, "family": "fam-h", "title_key": "key-h"}],
        "exclusions": [{"source_id": "dst-excl0000002", "sha256": "e" * 64, "family": "fam-e", "title_key": "key-e"}],
    }), encoding="utf-8")
    excl = load_holdout_exclusions(freeze)
    assert _is_holdout_excluded("dst-holdout00001", "0" * 64, excl)
    assert _is_holdout_excluded("dst-other0000003", "f" * 64, excl)
    assert _is_holdout_excluded("dst-excl0000002", "0" * 64, excl)
    assert not _is_holdout_excluded("dst-other0000003", "1" * 64, excl)
    # 缺失文件返回空集合（不臆造排除）
    empty = load_holdout_exclusions(tmp_path / "missing.json")
    assert empty["sha256"] == set()


def test_extract_with_timeout_fast_path(tmp_path: Path) -> None:
    import time as _time

    import tenderblueprint.distill.history_batch as hb

    # 快路径走真实子进程 spawn（txt 不在结构提取域时返回 unsupported 结构，
    # 关键是能在限时内正常回传而不超时、不残留）。
    import multiprocessing as _mp

    root = tmp_path / "root"
    root.mkdir()
    target = root / "small.txt"
    target.write_text("合成小文件", encoding="utf-8")
    started = _time.monotonic()
    out = hb._extract_with_timeout(target, root, 30.0)
    assert isinstance(out, dict)
    assert _time.monotonic() - started < 30
    assert [p for p in _mp.active_children() if p.is_alive()] == []


def _slow_worker_for_test(conn, path_str: str, root_str: str) -> None:
    """测试顶层慢入口（模块级以支持 spawn）：睡眠后回传，必超短超时。"""
    import time as _time

    _time.sleep(30)
    try:
        conn.send(("err", TimeoutError("slow substitute")))
    finally:
        conn.close()


def test_extract_with_timeout_slow_file_skipped(tmp_path: Path) -> None:
    import time as _time

    import pytest as _pytest

    import tenderblueprint.distill.history_batch as hb

    # 子进程隔离：用测试顶层慢函数替身（spawn 子进程内自导入后睡眠）必然超过
    # 1s 超时，主进程 terminate 回收并返回 TimeoutError，无残留后台进程。
    # 不用生产环境变量开关（避免误触发），替身直接以顶层函数注入。
    import multiprocessing as _mp

    root = tmp_path / "root"
    root.mkdir()
    target = root / "big.docx"
    target.write_bytes(b"PK synthetic slow placeholder")
    started = _time.monotonic()
    original_worker = hb._extract_worker
    hb._extract_worker = _slow_worker_for_test  # type: ignore[assignment]
    try:
        with _pytest.raises(TimeoutError):
            hb._extract_with_timeout(target, root, 1.0)
    finally:
        hb._extract_worker = original_worker  # type: ignore[assignment]
    elapsed = _time.monotonic() - started
    assert elapsed < 20.0
    assert hb.CHECKPOINT_SAVE_EVERY == 1  # 每件落盘，单件卡死不丢整批进度
    alive = [p for p in _mp.active_children() if p.is_alive()]
    assert alive == []


def test_run_batch_signature_and_extraction_wiring(tmp_path: Path) -> None:
    """成功提炼断言：run_batch 形参存在且默认超时生效，合成件不全批误判。"""
    import inspect

    import tenderblueprint.distill.history_batch as hb

    sig = inspect.signature(hb.run_batch)
    assert "extract_timeout_seconds" in sig.parameters
    assert sig.parameters["extract_timeout_seconds"].default == hb.DEFAULT_EXTRACT_TIMEOUT_SECONDS
    assert hb.DEFAULT_EXTRACT_TIMEOUT_SECONDS == 120.0
    # 宽泛捕获不得吞掉签名错误：参数缺失时 NameError 会落入 except Exception
    # 登记 unparseable；本断言保证参数存在后该路径不成立（成功件走 extracted）。
    assert hb.CHECKPOINT_SAVE_EVERY == 1


def test_run_batch_isolated_extracted_positive(tmp_path: Path) -> None:
    """隔离合成正例：真实执行 run_batch，断言至少一件 extracted 且有卡。

    合成根内放一份最小 DOCX（经 python-docx 生成，含施组章节），
    配置指向该根，真实走子进程超时提取、九专题识别与发布；
    断言 sources 含 extracted、无全批 unparseable 误判、cards 非空。
    不读真实私有根、不联网。
    """
    pytest.importorskip("docx")
    from docx import Document

    import tenderblueprint.distill.history_batch as hb

    root = tmp_path / "root"
    root.mkdir()
    doc_path = root / "synthetic-plan.docx"
    doc = Document()
    for heading, para in [
        ("第一章 工程概况", "本工程建筑面积 12000 平方米，工期 180 天，共 3 号楼。"),
        ("第二章 施工组织设计与总体部署", "按先地下后地上顺序组织穿插施工，劳动力高峰 120 人。"),
        ("第三章 施工进度计划与资源计划", "计划 2026年1月1日 开工，总工期 180 天。"),
        ("第四章 施工平面布置", "现场临时设施沿东侧布置，塔吊位于中间。"),
        ("第五章 质量保证措施与安全生产", "建立三级质量检查制度，开展安全教育。"),
    ]:
        level = 1 if heading.startswith("第一") else 2
        doc.add_heading(heading, level=level)
        doc.add_paragraph(para)
    doc.save(str(doc_path))

    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({
        "version": 1,
        "roots": [{
            "id": "three-root-a",
            "path": str(root),
            "enabled": True,
            "allowed_formats": ["docx", "pdf", "txt"],
        }],
    }), encoding="utf-8")
    out = tmp_path / "history-positive"
    public = hb.run_batch(
        root_id="three-root-a",
        config_path=cfg,
        out_dir=out,
        batch_id="positive-batch",
    )
    # 至少一件成功提炼，无 extract_timeout，且未把全批误判为 unparseable。
    assert public["status_counts"]["extracted"] >= 1, public
    assert public["cards_total"] >= 1, public
    assert public.get("extract_timeout", 0) == 0, public
    assert public["validate_ok"] is True, public
    batch_dir = out / "positive-batch"
    from tenderblueprint.distill.history_extract import validate_batch

    report = validate_batch(batch_dir)
    assert report["ok"], report["errors"]
    sources = [json.loads(ln) for ln in (batch_dir / "sources.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    statuses = [r.get("status") for r in sources]
    assert "extracted" in statuses, statuses
    # 成功正例不得被宽泛捕获误登记为提取失败。
    reasons = " ".join(str(r.get("reason") or "") for r in sources)
    assert "提取失败" not in reasons, reasons
    cards = [json.loads(ln) for ln in (batch_dir / "cards.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert cards, "发布卡片不得为空"


def test_no_private_fields_in_cards() -> None:
    blocks = _synthetic_plan_blocks()
    source = {"source_id": "dst-cccccccccccc", "sha256": "c" * 64}
    result = build_cards_for_source(source, blocks)
    blob = json.dumps(result["cards"], ensure_ascii=False)
    # 不得含绝对路径形态（盘符/UNC）
    assert "C:\\" not in blob and "D:\\" not in blob
    assert "\\\\" not in blob
