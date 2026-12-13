"""S52 留验与质量评测测试（合成数据，不查询服务、不读真实留验/队列）。

覆盖：CER 边界（0、恰好 2%、超过）与归一化、0 分母 unavailable、
图号图注配对缺图/缺注/多余、表格单元格多/少/错、数值单位否定词范围
差异、人工模板 pending、禁止模型自评显式错误、冻结配置与分层汇总。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

# 仓内脚本入口（与 test_book_batch.py 同范式）；模块内自带 src 路径注入。
from scripts import book_quality as bq  # noqa: E402

from tenderblueprint.distill.book_ocr import (  # noqa: E402
    PROMPT_VERSION,
    ModelInfo,
    RenderParams,
)

_SYNTH_MODEL = {
    "name": "AuditAid/PaddleOCR-VL-1.8-GGUF:latest",
    "digest": "d" * 64,
    "size": 1817539554,
    "modified_at": "2026-12-12T21:50:20+08:00",
    "capabilities": ["completion", "vision"],
    "details": {"family": "paddleocr", "parameter_size": "466.65M"},
}


def _config(**over) -> bq.FrozenEvalConfig:
    return bq.build_frozen_config(_SYNTH_MODEL, **over)


def _write_held(tmp_path: Path, jobs) -> Path:
    path = tmp_path / "held.json"
    path.write_text(json.dumps({"jobs": jobs}, ensure_ascii=False), encoding="utf-8")
    return path


def _synth_held_jobs() -> list[dict]:
    jobs = []
    for i in range(1, 10):
        jobs.append(
            {
                "page_id": f"synth-source#p{i}",
                "status": "native_ok",
                "category": "body",
                "task_type": "body",
                "pdf_path": "synthetic-never-opened.pdf",  # 应被脱敏丢弃
            }
        )
    for i in range(10, 17):
        jobs.append(
            {
                "page_id": f"synth-source#p{i}",
                "status": "ocr_pending",
                "category": "table" if i <= 13 else "caption",
                "task_type": "table" if i <= 13 else "caption",
            }
        )
    return jobs


# ---------------------------------------------------------------------------
# CER：边界与归一化
# ---------------------------------------------------------------------------


def test_cer_zero_and_boundary_exact_two_percent() -> None:
    assert bq.levenshtein_distance("", "") == 0
    assert bq.levenshtein_distance("abc", "") == 3
    assert bq.levenshtein_distance("kitten", "sitting") == 3

    perfect = bq.compute_cer("正文内容完全一致", "正文内容完全一致")
    assert perfect["status"] == "available"
    assert perfect["numerator"] == 0 and perfect["denominator"] == 8
    assert perfect["cer_normalized"] == 0.0
    assert perfect["passed"] is True

    # 参考 50 字符、1 处编辑 -> 恰好 2%，阈值（≤）应通过。
    reference = "甲" * 50
    hypothesis = "甲" * 49 + "乙"
    exact = bq.compute_cer(reference, hypothesis)
    assert exact["edit_distance_normalized"] == 1
    assert exact["reference_length_normalized"] == 50
    assert exact["cer_normalized"] == pytest.approx(0.02)
    assert exact["passed"] is True

    # 2 处编辑 -> 4% 超过阈值。
    over = bq.compute_cer(reference, "甲" * 48 + "乙丙")
    assert over["cer_normalized"] == pytest.approx(0.04)
    assert over["passed"] is False


def test_cer_normalization_reported_separately_from_raw() -> None:
    assert bq.normalize_for_cer("ＡＢ１２。，；：？！（）") == "AB12.,;:?!()"
    assert bq.normalize_for_cer("甲 乙\n丙\t丁　戊") == "甲乙丙丁戊"

    result = bq.compute_cer("ＡＢ１２甲 乙", "AB12甲乙")
    assert result["edit_distance_raw"] > 0  # 原始逐字并不相等
    assert result["cer_raw"] > 0
    assert result["edit_distance_normalized"] == 0
    assert result["cer_normalized"] == 0.0
    assert result["passed"] is True
    assert result["threshold_applies_to"] == "cer_normalized"
    assert bq.NORMALIZATION_SPEC["case_folding"] is False


def test_cer_empty_reference_is_unavailable_not_zero_over_zero() -> None:
    for hypothesis in ("", "任意正文"):
        result = bq.compute_cer("", hypothesis)
        assert result["status"] == "unavailable"
        assert result["rate"] is None and result["cer_normalized"] is None
        assert result["passed"] is None  # 绝不以 0/0 冒充通过
        assert result["numerator"] == 0 and result["denominator"] == 0
        assert "cer:empty_reference" in result["uncovered_types"]


# ---------------------------------------------------------------------------
# 图号/表号图注配对
# ---------------------------------------------------------------------------


def test_caption_pairing_missing_figure_and_missing_caption() -> None:
    reference = [
        {"label": "图 1-1", "caption": "系统结构"},
        {"label": "图 1-2", "caption": "流程示意"},
        {"label": "表 2-1", "caption": "参数汇总"},
    ]
    # 图1-1 正确；图1-2 的标签在但图注为空（缺注）；表2-1 整条缺失（缺图/缺条）。
    hypothesis = [
        {"label": "图1-1", "caption": "系统 结构"},
        {"label": "图 1-02", "caption": ""},
    ]
    result = bq.evaluate_caption_pairing(reference, hypothesis)
    assert result["status"] == "available"
    assert result["numerator"] == 1 and result["denominator"] == 3
    assert result["rate"] == pytest.approx(1 / 3)
    assert result["passed"] is False
    assert result["missing_caption_labels"] == ["图1-2"]
    assert result["missing_figure_labels"] == ["表2-1"]
    assert "missing_caption" in result["uncovered_types"]
    assert "missing_figure" in result["uncovered_types"]
    assert result["by_kind"]["figure"]["numerator"] == 1
    assert result["by_kind"]["figure"]["denominator"] == 2
    assert result["by_kind"]["table"]["denominator"] == 1


def test_caption_pairing_from_text_blocks_extra_and_unlabeled() -> None:
    reference_text = "图 3-1 网络拓扑\n表 3-2 设备清单"
    hypothesis_text = "图３－１　网络拓扑\n图 9-9 多余图注"
    assert bq.extract_caption_labels(reference_text) == ["图3-1", "表3-2"]
    assert bq.normalize_caption_label("图 03-01") == "图3-1"
    assert bq.normalize_caption_label("无标签文本") is None

    result = bq.evaluate_caption_pairing(reference_text, hypothesis_text)
    assert result["numerator"] == 1 and result["denominator"] == 2
    assert result["extra_labels"] == ["图9-9"]
    assert result["missing_figure_labels"] == ["表3-2"]

    blocks = [
        {"kind": "paragraph", "text": "正文段落不计图注"},
        {"kind": "caption", "text": "图 1-1 系统结构"},
        {"kind": "table_row", "text": "甲 | 乙", "cells": ["甲", "乙"]},
    ]
    assert bq.flatten_caption_items(blocks) == [{"label": "图1-1", "caption": "系统结构"}]


def test_caption_unverified_human_text_not_counted_correct() -> None:
    """M3：人工图注为空时识别侧非空只算未核实，不得计正确或使 passed=True。"""
    reference = [
        {"label": "图1-1", "caption": ""},
        {"label": "图1-2", "caption": "系统结构示意图说明文字"},
    ]
    hypothesis = [
        {"label": "图1-1", "caption": "识别侧图注全文XYZ"},
        {"label": "图1-2", "caption": "系统结构示意图说明文字"},
    ]
    result = bq.evaluate_caption_pairing(reference, hypothesis)
    assert result["numerator"] == 1 and result["denominator"] == 2
    assert result["unverified_count"] == 1
    assert result["rate"] == pytest.approx(0.5)
    assert result["passed"] is False
    assert "unverified_caption_text" in result["uncovered_types"]
    # 图注全文不得进入结果（M5）。
    blob = json.dumps(result, ensure_ascii=False)
    assert "识别侧图注全文XYZ" not in blob
    assert "系统结构示意图说明文字" not in blob

    # 全部未核实时：分母非 0、分子 0，不通过（不是 unavailable，也不是通过）。
    only_unverified = bq.evaluate_caption_pairing(
        [{"label": "图1-1", "caption": ""}],
        [{"label": "图1-1", "caption": "只有识别侧的文字"}],
    )
    assert only_unverified["status"] == "available"
    assert only_unverified["numerator"] == 0
    assert only_unverified["rate"] == 0.0
    assert only_unverified["passed"] is False
    assert only_unverified["unverified_count"] == 1


def test_caption_and_cell_zero_denominator_unavailable() -> None:
    pairing = bq.evaluate_caption_pairing([], [{"label": "图1-1", "caption": "x"}])
    assert pairing["status"] == "unavailable"
    assert pairing["numerator"] == 0 and pairing["denominator"] == 0
    assert pairing["rate"] is None and pairing["passed"] is None
    assert "figure_caption_pairing" in pairing["uncovered_types"]
    assert pairing["extra_labels"] == ["图1-1"]

    cells = bq.evaluate_table_cells([], [{"row": 0, "col": 0, "text": "x"}])
    assert cells["status"] == "unavailable"
    assert cells["rate"] is None and cells["passed"] is None
    assert "table_cells" in cells["uncovered_types"]
    assert cells["extra_cells"]


# ---------------------------------------------------------------------------
# 表格单元格：多 / 少 / 错
# ---------------------------------------------------------------------------


def test_table_cells_missing_extra_and_mismatched() -> None:
    reference = {
        "tables": [
            {
                "table_label": "表 2-1",
                "cells": [
                    {"row": 0, "col": 0, "text": "项目"},
                    {"row": 0, "col": 1, "text": "数值（万元）"},
                    {"row": 1, "col": 0, "text": "投资"},
                    {"row": 1, "col": 1, "text": "120"},
                    {"row": 2, "col": 1, "text": "仅限春季"},
                ],
            }
        ]
    }
    hypothesis = [
        {"table": "表2-1", "row": 0, "col": 0, "text": "项 目"},
        {"table": "表2-1", "row": 0, "col": 1, "text": "数值(万元)"},
        {"table": "表2-1", "row": 1, "col": 0, "text": "投资额"},  # 错
        {"table": "表2-1", "row": 1, "col": 1, "text": "120"},  # 对
        # row2 缺失（少）
        {"table": "表2-1", "row": 3, "col": 0, "text": "多余单元格"},  # 多
    ]
    result = bq.evaluate_table_cells(reference, hypothesis)
    assert result["numerator"] == 3 and result["denominator"] == 5
    assert result["rate"] == pytest.approx(0.6)
    assert result["passed"] is False
    assert [(c["row"], c["col"]) for c in result["missing_cells"]] == [(2, 1)]
    assert [(c["row"], c["col"]) for c in result["extra_cells"]] == [(3, 0)]
    assert len(result["mismatched_cells"]) == 1
    assert result["mismatched_cells"][0]["status"] == "mismatched"
    assert result["mismatched_cells"][0]["table"] == "表2-1"
    assert "text" not in result["missing_cells"][0]
    assert "text" not in result["extra_cells"][0]
    assert "reference" not in result["mismatched_cells"][0]
    assert {"missing_cells", "mismatched_cells", "extra_cells"} <= set(result["uncovered_types"])


def test_table_cells_from_markdown_blocks_and_duplicate_coord_rejected() -> None:
    markdown = "| 项目 | 数值 |\n| --- | --- |\n| 投资 | 120 |\n注：仅供参考"
    blocks = [
        {"kind": "table_row", "text": "项目 | 数值", "cells": ["项目", "数值"]},
        {"kind": "table_row", "text": "投资 | 120"},  # 无 cells 时按 text 的 | 切分
        {"kind": "table_row", "text": "注：脚注", "cells": ["注：脚注"]},
        {"kind": "caption", "text": "注：脚注行", "cells": ["注：脚注行"], "flags": ["footnote"]},
    ]
    reference = [[{"text": "项目"}, {"text": "数值"}], [{"text": "投资"}, {"text": "120"}]]
    # grid 行内 dict 用其 text（无 row/col 时按位置）。
    assert len(bq.flatten_cells(markdown)) == 4
    assert len(bq.flatten_cells(blocks)) == 4

    result = bq.evaluate_table_cells(reference, blocks)
    assert result["numerator"] == 4 and result["denominator"] == 4
    assert result["rate"] == 1.0 and result["passed"] is True

    with pytest.raises(bq.BookQualityError, match="坐标重复"):
        bq.evaluate_table_cells(
            [{"row": 0, "col": 0, "text": "a"}, {"row": 0, "col": 0, "text": "b"}], []
        )


# ---------------------------------------------------------------------------
# 数值 / 单位 / 范围 / 否定词
# ---------------------------------------------------------------------------


def test_numeric_unit_negation_and_scope_differences() -> None:
    reference = (
        "面积不得小于 120 平方米，温度范围为 20～30 ℃，"
        "高度 3.5 米，长度 100～200 mm，费用 1,200 元，"
        "本规定仅适用于住宅建筑，不适用于工业建筑；"
        "距离图 1-2 不计数值。"
    )
    hypothesis = (
        "面积不得小于 120 平方厘米，温度范围为 20～35 ℃，"
        "高度 3.6 米，长度 100 至 200 mm，"
        "本规定适用于住宅建筑，不适用于工业建筑；"
        "距离图 1-2 不计数值。"
    )
    result = bq.check_numeric_fidelity(reference, hypothesis)
    assert result["status"] == "diff_found" and result["passed"] is False
    types = [d["type"] for d in result["differences"]]
    # 单位错（平方米->平方厘米）、范围上限错、数值错；图号不计入数值提及。
    assert "unit_mismatch" in types
    assert "range_value_mismatch" in types
    assert "numeric_value_mismatch" in types
    # 费用 1,200 元 在识别侧缺失。
    assert "numeric_missing_in_hypothesis" in types
    # 否定/范围词：参考有“仅适用于”等，识别侧变化按词条计数列差异。
    assert any(d["type"].startswith("scope_") for d in result["differences"])
    assert any(d.get("cue") == "仅适用于" for d in result["differences"])
    # 否定词“不得 / 不小于 / 不适用于”两侧一致时不应误报。
    assert not any(d.get("cue") in {"不得", "不小于"} for d in result["differences"])
    assert all("图 1-2" not in d.get("detail", "") for d in result["differences"])


def test_numeric_negation_word_added_is_detected_and_clean_pass() -> None:
    reference = "本条适用于市政工程，工期为 90 天。"
    bad = "本条仅适用于市政工程，工期不得超过 90 天。"
    result = bq.check_numeric_fidelity(reference, bad)
    assert result["status"] == "diff_found"
    cues = {d.get("cue") for d in result["differences"]}
    assert "不得" in cues or "仅适用于" in cues

    clean = bq.check_numeric_fidelity(reference, reference)
    assert clean["status"] == "pass" and clean["passed"] is True
    assert clean["differences"] == []

    mentions = bq.extract_numeric_mentions("温度 20～30 ℃，面积 120㎡，图 1-2 不计")
    kinds = [(m["kind"], m["unit"]) for m in mentions]
    assert ("range", "℃") in kinds
    assert ("value", "m²") in kinds  # ㎡ 归一化为 m² 一类


def test_numeric_unrecognized_unit_pending_and_empty_unavailable() -> None:
    result = bq.check_numeric_fidelity("坡度为 5 弧度单位xyz，", "坡度为 5 弧度单位xyz，")
    assert result["status"] == "pass"
    # 紧跟未识别单位样文本 -> 待核，不静默当通过项掩盖。
    assert any(p["type"] == "unrecognized_unit" for p in result["pending_items"])

    empty = bq.check_numeric_fidelity("", "")
    assert empty["status"] == "unavailable"
    assert empty["passed"] is None

    plain = bq.check_numeric_fidelity("正文没有可核数值。", "正文没有可核数值。")
    assert plain["status"] == "pass"
    assert any(p["type"] == "no_checkable_items" for p in plain["pending_items"])


# ---------------------------------------------------------------------------
# 冻结配置：参数摘要 / ModelInfo / s38 meta（合成队列文件，不查服务）
# ---------------------------------------------------------------------------


def test_frozen_config_from_parameter_and_model_info() -> None:
    cfg = _config()
    assert cfg.eval_version == bq.EVAL_VERSION
    assert cfg.prompt_version == PROMPT_VERSION
    assert cfg.render_params == RenderParams().to_dict()
    assert cfg.model_summary["digest_prefix"] == "d" * 16
    assert "digest" not in cfg.model_summary  # 只存前缀，不存完整摘要原文
    assert cfg.fingerprint() == _config().fingerprint()
    assert cfg.fingerprint() != _config(eval_version="book-quality-eval/2").fingerprint()
    payload = cfg.to_dict()
    assert payload["thresholds"] == {
        "cer_max": 0.02,
        "caption_pairing_min": 0.95,
        "table_cell_min": 0.95,
    }

    info = ModelInfo(
        name=_SYNTH_MODEL["name"],
        digest="e" * 64,
        size=123,
        capabilities=["vision"],
        details={"family": "paddleocr"},
    )
    from_info = bq.build_frozen_config(model_info=info, render_params=RenderParams(dpi=200))
    assert from_info.model_summary["digest_prefix"] == "e" * 16
    assert from_info.to_dict()["prompt_sha256"] == cfg.prompt_sha256

    with pytest.raises(bq.BookQualityError) as ei:
        bq.build_frozen_config()
    assert ei.value.code == "frozen_config_invalid"


def _make_s38_queue(tmp_path: Path, *, held_ids: set[str]) -> Path:
    import sqlite3

    db_path = tmp_path / "queue.sqlite"
    meta = {
        "model": _SYNTH_MODEL["name"],
        "digest": "f" * 64,
        "prompt": "OCR:",
        "options": {"temperature": 0, "num_predict": 1600},
        "renderer": "synthetic-renderer/1",
        "pillow": "synthetic-pillow",
        "scale": 2.1,
        "longest": 1450,
        "region": "full",
        "rotation": "pdf",
        "stream": False,
        "inventory": "i" * 64,
    }

    def sig(pid: str, status: str, raw: str) -> str:
        import hashlib

        blob = json.dumps([pid, status, raw], sort_keys=True).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()

    with sqlite3.connect(db_path) as db:
        db.executescript(
            "CREATE TABLE meta(config TEXT);"
            "CREATE TABLE pages(id TEXT PRIMARY KEY,root TEXT,book TEXT,status TEXT,record TEXT,checksum TEXT);"
        )
        db.execute("INSERT INTO meta VALUES (?)", (json.dumps(meta),))
        for pid, status in (
            ("synth-source#p1", "review"),
            ("synth-source#p10", "isolated"),
        ):
            record = {
                "page": 1,
                "response": {"response": "合成识别正文", "done_reason": "stop"},
                "size": (800, 1000),
                "issues": [] if status == "review" else ["token_repeat_limit"],
                "attempts": 1,
                "elapsed": 0.5,
                "held": pid in held_ids,
            }
            raw = json.dumps(record, ensure_ascii=False)
            db.execute(
                "INSERT INTO pages VALUES (?,?,?,?,?,?)",
                (pid, "r", "b", status, raw, sig(pid, status, raw)),
            )
    return db_path


def test_s38_queue_meta_freezes_config_and_text_is_only_for_private_use(tmp_path: Path) -> None:
    queue_path = _make_s38_queue(tmp_path, held_ids={"synth-source#p1"})
    loaded = bq.load_s38_queue(queue_path)
    assert loaded["meta"]["digest"] == "f" * 64
    assert loaded["records"]["synth-source#p1"]["text"] == "合成识别正文"
    assert loaded["records"]["synth-source#p1"]["size"] == [800, 1000]
    assert loaded["records"]["synth-source#p10"]["issues"] == ["token_repeat_limit"]

    cfg = bq.build_frozen_config(queue_meta=loaded["meta"])
    assert cfg.model_summary["digest_prefix"] == "f" * 16
    assert cfg.queue_render["longest"] == 1450
    assert cfg.generation_options["temperature"] == 0
    assert cfg.to_dict()["prompt_source"] == "s38_queue_meta"

    from_file = bq.frozen_config_from_s38_queue(queue_path)
    assert from_file.fingerprint() == cfg.fingerprint()


def test_s38_queue_non_dict_record_fails_closed(tmp_path: Path) -> None:
    """M2：队列中合法 JSON 但非字典的记录不得静默跳过（fail-closed）。"""
    import hashlib
    import sqlite3

    db_path = tmp_path / "bad-queue.sqlite"
    meta = {"model": _SYNTH_MODEL["name"], "digest": "f" * 64, "prompt": "OCR:"}

    def sig(pid: str, status: str, raw: str) -> str:
        blob = json.dumps([pid, status, raw], sort_keys=True).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()

    with sqlite3.connect(db_path) as db:
        db.executescript(
            "CREATE TABLE meta(config TEXT);"
            "CREATE TABLE pages(id TEXT PRIMARY KEY,root TEXT,book TEXT,status TEXT,record TEXT,checksum TEXT);"
        )
        db.execute("INSERT INTO meta VALUES (?)", (json.dumps(meta),))
        pid, status = "synth-source#p1", "review"
        raw = json.dumps(["not", "a", "dict"], ensure_ascii=False)  # checksum 合法、类型非法
        db.execute(
            "INSERT INTO pages VALUES (?,?,?,?,?,?)",
            (pid, "r", "b", status, raw, sig(pid, status, raw)),
        )
    with pytest.raises(bq.BookQualityError) as ei:
        bq.load_s38_queue(db_path)
    assert ei.value.code == "queue_unreadable"
    assert "不是 JSON 对象" in str(ei.value)


# ---------------------------------------------------------------------------
# 留验记录：16 条、分层、计数、脱敏
# ---------------------------------------------------------------------------


def test_load_held_records_counts_strata_and_sanitizes_paths(tmp_path: Path) -> None:
    path = _write_held(tmp_path, _synth_held_jobs())
    records = bq.load_held_records(path)
    assert len(records) == 16
    summary = bq.summarize_held(records)
    assert summary["by_status"] == {"native_ok": 9, "ocr_pending": 7}
    # 本地真实留验的类别分布不在此编造；合成类别仅验证分层计数路径。
    assert summary["by_category"]["body"] == 9
    assert all("pdf_path" not in r for r in records)


def test_load_held_records_rejects_count_unknown_status_and_duplicates(tmp_path: Path) -> None:
    short = _write_held(tmp_path, _synth_held_jobs()[:3])
    with pytest.raises(bq.BookQualityError) as ei:
        bq.load_held_records(path=short)
    assert ei.value.code == "held_count_mismatch"

    jobs = _synth_held_jobs()
    jobs[0] = {**jobs[0], "status": "done"}
    bad_status = _write_held(tmp_path, jobs)
    with pytest.raises(bq.BookQualityError, match="未知"):
        bq.load_held_records(bad_status)

    jobs = _synth_held_jobs()
    jobs[1] = {**jobs[1], "page_id": jobs[0]["page_id"]}
    dup = _write_held(tmp_path, jobs)
    with pytest.raises(bq.BookQualityError, match="重复"):
        bq.load_held_records(dup)

    with pytest.raises(bq.BookQualityError) as ei2:
        bq.load_held_records(tmp_path / "missing.json")
    assert ei2.value.code == "held_file_missing"


# ---------------------------------------------------------------------------
# 人工模板：pending、拒绝覆盖、CSV
# ---------------------------------------------------------------------------


def test_human_template_is_pending_and_refuses_overwrite(tmp_path: Path) -> None:
    records = bq.load_held_records(_write_held(tmp_path, _synth_held_jobs()))
    cfg = _config()
    template = bq.build_human_transcription_template(records, frozen_config=cfg)
    assert template["status"] == "pending"
    assert template["page_count"] == 16
    assert all(page["status"] == "pending" for page in template["pages"])
    assert all(page["reference_source"] == "human_transcription" for page in template["pages"])
    assert template["frozen_config_fingerprint"] == cfg.fingerprint()
    assert "禁止" in template["pages"][0]["notes"]

    out_dir = tmp_path / "private-out"
    out = bq.write_human_template(out_dir / "template.json", records, frozen_config=cfg)
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["status"] == "pending"
    assert written["pages"][0]["body_reference_text"] == ""

    with pytest.raises(bq.BookQualityError) as ei:
        bq.write_human_template(out, records, frozen_config=cfg)
    assert ei.value.code == "human_template_exists"

    bq.write_human_template(out, records, frozen_config=cfg, overwrite=True)
    csv_path = bq.write_human_template(
        out_dir / "template.csv", records, overwrite=True, fmt="csv"
    )
    csv_text = csv_path.read_text(encoding="utf-8")
    assert csv_text.startswith("page_id,status,stratum")
    assert "synth-source#p1" in csv_text and ",pending," in csv_text


def test_write_template_rejects_repo_output_by_default(tmp_path: Path) -> None:
    records = [{"page_id": "synth-source#p1", "status": "native_ok", "category": "body"}]
    with pytest.raises(bq.BookQualityError) as ei:
        bq.write_human_template(REPO_ROOT / "template-should-not-write.json", records)
    assert ei.value.code == "output_inside_repository_forbidden"
    assert not (REPO_ROOT / "template-should-not-write.json").exists()


# ---------------------------------------------------------------------------
# 参考来源门禁：禁止模型自评
# ---------------------------------------------------------------------------


def test_model_self_evaluation_reference_is_explicit_error() -> None:
    assert bq.classify_reference_source("model self-evaluation") == "forbidden"
    assert bq.classify_reference_source("human_transcription") == "allowed"
    assert bq.classify_reference_source(None) == "undeclared"

    for source in ("model_self_evaluation", "MODEL", "ocr_output", "llm-output"):
        with pytest.raises(bq.BookQualityError) as ei:
            bq.require_human_reference(source, page_id="synth-source#p1")
        assert ei.value.code == "model_self_evaluation_forbidden"

    case = {
        "page_id": "synth-source#p1",
        "reference_source": "model_self_evaluation",
        "reference_text": "识别正文自身",
        "hypothesis_text": "识别正文自身",
    }
    with pytest.raises(bq.BookQualityError) as ei2:
        bq.evaluate_cases([case], _config())
    assert ei2.value.code == "model_self_evaluation_forbidden"


# ---------------------------------------------------------------------------
# evaluate_cases：缺对照 pending、分层与聚合、数值核实接入
# ---------------------------------------------------------------------------


def test_evaluate_without_human_reference_is_pending_unavailable() -> None:
    held_records = _synth_held_jobs()
    cases = bq.build_cases_from_held_and_queue(
        held_records,
        {"synth-source#p1": {"text": "合成识别正文", "status": "review", "issues": []}},
    )
    report = bq.evaluate_cases(cases, _config(), held_records=[dict(r) for r in held_records])
    assert report["status"] == "unavailable"
    assert report["metrics"]["cer"]["status"] == "unavailable"
    assert report["metrics"]["cer"]["denominator"] == 0
    assert report["metrics"]["cer"]["rate"] is None
    assert report["metrics"]["cer"]["passed"] is None
    assert report["held"]["record_count"] == 16
    assert report["held"]["by_status"] == {"native_ok": 9, "ocr_pending": 7}
    assert report["held"]["used_for_tuning"] is False
    assert report["held"]["guard"] == bq.HELD_GUARD_NOTICE
    assert report["pending_items"]
    assert all(c["status"] == "pending_human_reference" for c in report["cases"])
    # 报告不得回吐识别正文原文。
    assert "合成识别正文" not in json.dumps(report, ensure_ascii=False)


def test_evaluate_with_human_reference_stratified_and_numeric_check() -> None:
    reference_text = "面积不得小于 120 平方米，工期为 90 天。" * 3
    cases = [
        {
            "page_id": "synth-source#p1",
            "status": "native_ok",
            "category": "body",
            "reference_source": "human_transcription",
            "reference_text": reference_text,
            "hypothesis_text": reference_text,
            "reference_captions": [{"label": "图1-1", "caption": "系统结构"}],
            "hypothesis_captions": [{"label": "图1-1", "caption": "系统结构"}],
            "reference_cells": [{"table": "表2-1", "row": 0, "col": 0, "text": "投资"}],
            "hypothesis_cells": [{"table": "表2-1", "row": 0, "col": 0, "text": "投资"}],
        },
        {
            "page_id": "synth-source#p10",
            "status": "ocr_pending",
            "category": "table",
            # 无 reference_source -> 未声明，整页不予计算（pending）。
            "hypothesis_text": "合成识别正文",
        },
    ]
    report = bq.evaluate_cases(cases, _config())
    assert report["metrics"]["cer"]["status"] == "available"
    assert report["metrics"]["cer"]["passed"] is True
    assert report["metrics"]["cer"]["numerator"] == 0
    assert report["metrics"]["caption_pairing"]["rate"] == 1.0
    assert report["metrics"]["caption_pairing"]["passed"] is True
    assert report["metrics"]["table_cells"]["rate"] == 1.0
    assert report["status"] == "passed_with_uncovered"  # p10 未覆盖如实列出
    by_status = report["strata"]["by_status"]
    assert by_status["native_ok"]["metrics"]["cer"]["denominator"] > 0
    assert by_status["ocr_pending"]["pending_human_reference_count"] == 1
    assert by_status["ocr_pending"]["metrics"]["cer"]["status"] == "unavailable"
    case1 = next(c for c in report["cases"] if c["page_id"] == "synth-source#p1")
    assert case1["numeric_check"]["status"] == "pass"
    assert case1["numeric_check"]["differences"] == []
    assert "面积不得小于" not in json.dumps(report, ensure_ascii=False)


def test_merge_human_template_filled_case_evaluates() -> None:
    held_records = [
        {"page_id": "synth-source#p1", "status": "native_ok", "category": "body"},
    ]
    cases = bq.build_cases_from_held_and_queue(held_records, {})
    assert cases[0]["hypothesis_text"] is None

    template = bq.build_human_transcription_template(held_records)
    template["pages"][0]["body_reference_text"] = "人工正文一二三四五六七八九十。"
    template["pages"][0]["caption_annotations"] = [{"label": "图1-1", "caption": "示意"}]
    merged = bq.merge_human_references(cases, template)
    merged[0]["hypothesis_text"] = "人工正文一二三四五六七八九十。"
    merged[0]["hypothesis_captions"] = [{"label": "图1-1", "caption": "示意"}]
    assert cases[0].get("reference_text") is None  # 入参不变

    report = bq.evaluate_cases(merged, _config())
    assert report["metrics"]["cer"]["passed"] is True
    assert report["metrics"]["caption_pairing"]["passed"] is True
    assert report["reference_sources"] == {"human_transcription": 1}


def test_evaluate_cases_rejects_duplicate_page_id() -> None:
    """M3：重复 page_id 入口报错，禁止聚合重复计数。"""
    case = {
        "page_id": "synth-source#p1",
        "status": "native_ok",
        "reference_source": "human_transcription",
        "reference_text": "人工正文",
        "hypothesis_text": "人工正文",
    }
    with pytest.raises(bq.BookQualityError) as ei:
        bq.evaluate_cases([case, dict(case)], _config())
    assert ei.value.code == "case_invalid"
    assert "重复" in str(ei.value)


def test_report_contains_no_long_caption_or_cell_text() -> None:
    """M5：报告(私有目录落盘内容)只留标签/坐标/状态与计数，不留图注/单元格全文。"""
    long_caption_ref = "人工图注长文本甲乙丙丁戊己庚辛壬癸共十字符余"
    long_caption_hyp = "识别图注长文本完全不同的另一段说明文字"
    long_cell_ref = "人工单元格长文本一二三四五六七八九十"
    long_cell_hyp = "识别单元格长文本完全不同的一段内容"
    cases = [
        {
            "page_id": "synth-source#p1",
            "status": "native_ok",
            "category": "table",
            "reference_source": "human_transcription",
            "reference_text": "正文人工对照短句。",
            "hypothesis_text": "正文人工对照短句。",
            "reference_captions": [{"label": "图1-1", "caption": long_caption_ref}],
            "hypothesis_captions": [{"label": "图1-1", "caption": long_caption_hyp}],
            "reference_cells": [
                {"table": "表2-1", "row": 0, "col": 0, "text": long_cell_ref},
                {"table": "表2-1", "row": 0, "col": 1, "text": "仅在参考侧的长单元格文本"},
            ],
            "hypothesis_cells": [
                {"table": "表2-1", "row": 0, "col": 0, "text": long_cell_hyp},
                {"table": "表2-1", "row": 5, "col": 5, "text": "仅在识别侧多出的长单元格文本"},
            ],
        }
    ]
    report = bq.evaluate_cases(cases, _config())
    blob = json.dumps(report, ensure_ascii=False)
    for forbidden in (
        long_caption_ref,
        long_caption_hyp,
        long_cell_ref,
        long_cell_hyp,
        "仅在参考侧的长单元格文本",
        "仅在识别侧多出的长单元格文本",
    ):
        assert forbidden not in blob
    # 分子/分母、差异计数、标签与状态仍在。
    assert report["metrics"]["caption_pairing"]["denominator"] == 1
    assert report["metrics"]["caption_pairing"]["mismatched_count"] == 1
    assert report["metrics"]["table_cells"]["denominator"] == 2
    assert report["metrics"]["table_cells"]["missing_cell_count"] == 1
    assert report["metrics"]["table_cells"]["mismatched_cell_count"] == 1
    assert report["metrics"]["table_cells"]["extra_cell_count"] == 1
    case_metric = report["cases"][0]["metrics"]
    assert case_metric["caption_pairing"]["mismatched_labels"] == [
        {"label": "图1-1", "status": "caption_text_mismatch"}
    ]
    assert case_metric["table_cells"]["missing_cells"][0]["status"] == "missing"
    assert case_metric["table_cells"]["extra_cells"][0]["status"] == "extra"
    assert case_metric["table_cells"]["mismatched_cells"][0]["status"] == "mismatched"


def test_evaluate_zero_denominator_case_does_not_fake_pass() -> None:
    case = {
        "page_id": "synth-source#p1",
        "status": "native_ok",
        "reference_source": "human_transcription",
        "reference_text": "",
        "hypothesis_text": "",
    }
    report = bq.evaluate_cases([case], _config())
    assert report["metrics"]["cer"]["status"] == "unavailable"
    assert report["metrics"]["cer"]["passed"] is None
    assert report["status"] == "unavailable"
    assert "cer" in report["uncovered_types"]


# ---------------------------------------------------------------------------
# CLI：template / evaluate / check-text（合成文件，均在 tmp_path）
# ---------------------------------------------------------------------------


def test_cli_template_and_evaluate_with_synthetic_files(tmp_path: Path, capsys) -> None:
    held_path = _write_held(tmp_path, _synth_held_jobs())
    out_dir = tmp_path / "private-out"
    rc = bq.main(
        [
            "template",
            "--held", str(held_path),
            "--out", str(out_dir / "template.json"),
        ]
    )
    assert rc == 0
    template = json.loads((out_dir / "template.json").read_text(encoding="utf-8"))
    assert template["status"] == "pending" and template["page_count"] == 16
    # L1：stdout 只回文件名，不打印绝对路径。
    out_cli = capsys.readouterr().out
    payload_cli = json.loads(out_cli)
    assert payload_cli["output_file"] == "template.json"
    assert str(out_dir) not in out_cli and str(tmp_path) not in out_cli

    queue_path = _make_s38_queue(tmp_path, held_ids=set())
    report_dir = tmp_path / "report-out"
    rc = bq.main(
        [
            "evaluate",
            "--held", str(held_path),
            "--queue", str(queue_path),
            "--out-dir", str(report_dir),
        ]
    )
    # 缺人工对照 -> unavailable 的诚实退出码 2（不冒充通过）。
    assert rc == 2
    eval_cli = capsys.readouterr().out
    eval_payload = json.loads(eval_cli)
    assert eval_payload["report_file"] == "book-quality-report.json"
    assert eval_payload["template_file"] == "human-transcription-template.json"
    assert str(report_dir) not in eval_cli and str(tmp_path) not in eval_cli
    report = json.loads((report_dir / "book-quality-report.json").read_text(encoding="utf-8"))
    assert report["status"] == "unavailable"
    assert report["frozen_config"]["model_summary"]["digest_prefix"] == "f" * 16
    assert (report_dir / "human-transcription-template.json").is_file()
    assert "synthetic-never-opened.pdf" not in json.dumps(report, ensure_ascii=False)

    ref = tmp_path / "ref.txt"
    hyp = tmp_path / "hyp.txt"
    ref.write_text("工期 90 天，不得提前。", encoding="utf-8")
    hyp.write_text("工期 90 天，不得提前。", encoding="utf-8")
    assert bq.main(["check-text", "--reference-file", str(ref), "--hypothesis-file", str(hyp)]) == 0
    hyp.write_text("工期 91 天，必须提前。", encoding="utf-8")
    assert bq.main(["check-text", "--reference-file", str(ref), "--hypothesis-file", str(hyp)]) == 1
