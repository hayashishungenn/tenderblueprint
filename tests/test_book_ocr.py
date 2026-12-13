"""S29 本地书籍 OCR 测试：mock HTTP + 合成 PDF/PNG 页（无真实资料）。

真实 Ollama 用例标 ``real_ocr``：仅在书籍私有配置存在且本机模型可达时
执行，断言只看结构/状态/计数，绝不把真实识别文本写入断言或输出；
完整结果只写私有工作区（%LOCALAPPDATA%\\TenderBlueprint\\book-workspace\\s29）。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from tenderblueprint.distill.book_contracts import PAGE_STATUSES, block_id, page_id
from tenderblueprint.distill.book_ocr import (
    TASK_TYPES,
    BookOcrError,
    CacheStore,
    OcrQueue,
    OllamaClient,
    OllamaConfig,
    PageJob,
    RenderParams,
    Tile,
    build_prompt,
    cache_key,
    detect_output_format,
    link_cross_page_tables,
    merge_tile_drafts,
    normalize_rotation,
    parse_ocr_text,
    render_pdf_page_image,
    split_image_tiles,
    tile_boxes,
)

MODEL = "AuditAid/PaddleOCR-VL-1.8-GGUF:latest"
_SHA = "a" * 64
_SOURCE_ID = "dst-" + "a" * 12


# ---------------------------------------------------------------------------
# 测试替身与合成页构造
# ---------------------------------------------------------------------------


class FakeTransport:
    """可编程传输：记录每次调用，按 responder 返回 (status, payload) 或抛错。"""

    def __init__(self, generate_responder=None, caps=("completion", "vision"), models_present=True):
        self.calls: list[tuple[str, str]] = []
        self.generate_responder = generate_responder or (lambda n: (200, {"response": "合成正文第一行\n合成正文第二行"}))
        self.caps = list(caps)
        self.models_present = models_present
        self._gen_no = 0

    def __call__(self, method, path, body, timeout):
        self.calls.append((method, path))
        if path == "/api/tags":
            models = (
                [
                    {
                        "name": MODEL,
                        "digest": "d5c8b75499be3420",
                        "size": 1817539554,
                        "modified_at": "2026-12-12T21:50:20+08:00",
                        "capabilities": self.caps,
                        "details": {"family": "paddleocr", "parameter_size": "466.65M"},
                    }
                ]
                if self.models_present
                else []
            )
            return 200, {"models": models}
        if path == "/api/show":
            return 200, {
                "capabilities": self.caps,
                "template": "合成模板",
                "details": {"family": "paddleocr"},
            }
        if path in ("/api/generate", "/api/chat"):
            if isinstance(body, dict) and body.get("keep_alive") == 0:
                return 200, {"response": ""}
            self._gen_no += 1
            return self.generate_responder(self._gen_no)
        raise AssertionError(f"未知路径 {path}")


def make_client(transport: FakeTransport, **over) -> OllamaClient:
    cfg = OllamaConfig(
        model=MODEL,
        connect_timeout=over.pop("connect_timeout", 2.0),
        read_timeout=over.pop("read_timeout", 30.0),
        **over,
    )
    return OllamaClient(cfg, transport=transport)


def make_image(width: int = 800, height: int = 1000, label: str = "synthetic"):
    """合成页图：白底 + 边框/线条 + 文案水印式标记（无真实资料）。"""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, width - 10, height - 10], outline="black", width=3)
    for y in range(60, height - 60, 60):
        draw.line([40, y, width - 40, y], fill="gray", width=2)
    draw.text((40, 30), label, fill="black")
    return img


def make_job(tmp: Path, page_no: int = 1, *, text_task: str = "body", w=800, h=1000, **kw) -> PageJob:
    return PageJob(
        page_id_value=page_id(_SOURCE_ID, page_no),
        page_no=page_no,
        source_id=_SOURCE_ID,
        file_sha256=_SHA,
        task_type=text_task,
        region=kw.pop("region", "full"),
        image=make_image(w, h),
        render=kw.pop("render", RenderParams(dpi=200, max_pixels=10**9)),
        **kw,
    )


def make_queue(tmp_path: Path, transport: FakeTransport, **kw) -> OcrQueue:
    return OcrQueue(
        make_client(transport),
        cache_dir=tmp_path / "cache",
        state_path=tmp_path / "state.json",
        **kw,
    )


# ---------------------------------------------------------------------------
# 模型探测 / 生成错误归类 / 超时
# ---------------------------------------------------------------------------


def test_probe_requires_model_and_vision() -> None:
    ok = make_client(FakeTransport()).probe_model()
    assert ok.has_vision
    assert ok.summary()["digest_prefix"] == "d5c8b75499be3420"

    with pytest.raises(BookOcrError) as ei:
        make_client(FakeTransport(models_present=False)).probe_model()
    assert ei.value.code == "ocr_model_unavailable"

    with pytest.raises(BookOcrError) as ei2:
        make_client(FakeTransport(caps=("completion",))).probe_model()
    assert ei2.value.code == "ocr_model_unavailable"


def test_generate_timeout_http_and_empty_classified() -> None:
    def timeout_transport(method, path, body, timeout):
        raise TimeoutError("read timeout")

    client = OllamaClient(OllamaConfig(model=MODEL, read_timeout=1.0), transport=timeout_transport)
    with pytest.raises(BookOcrError) as ei:
        client.generate_image(b"x", build_prompt("body"), "body")
    assert ei.value.code == "ocr_timeout"

    http_client = make_client(FakeTransport(generate_responder=lambda n: (500, {"error": "boom"})))
    with pytest.raises(BookOcrError) as ei2:
        http_client.generate_image(b"x", build_prompt("body"), "body")
    assert ei2.value.code == "ocr_request_failed"
    assert ei2.value.details["http_status"] == 500

    assert detect_output_format("") == "empty"
    assert detect_output_format("| a | b |\n|---|---|") == "markdown_table"
    assert detect_output_format('{"blocks": []}') == "json"


def test_prompt_templates_are_task_specific() -> None:
    prompts = {build_prompt(t) for t in TASK_TYPES}
    assert len(prompts) == len(TASK_TYPES)
    assert "LaTeX" in build_prompt("formula")
    assert "Markdown 表格" in build_prompt("table")
    with pytest.raises(ValueError):
        build_prompt("unknown-task")


# ---------------------------------------------------------------------------
# 缓存键 / 未知状态 / 损坏缓存
# ---------------------------------------------------------------------------


def test_cache_key_covers_every_dimension() -> None:
    base = dict(
        file_sha256=_SHA,
        page_no=3,
        region="full",
        render=RenderParams(dpi=200),
        model=MODEL,
        prompt_version="book-ocr-prompt/1",
        task_type="body",
    )
    key = cache_key(**base)
    assert key == cache_key(**base)  # 稳定
    for delta in (
        dict(file_sha256="b" * 64),
        dict(page_no=4),
        dict(region="caption-zone"),
        dict(render=RenderParams(dpi=300)),
        dict(model="other-model:latest"),
        dict(prompt_version="book-ocr-prompt/2"),
        dict(task_type="table"),
    ):
        assert cache_key(**{**base, **delta}) != key


def test_unknown_page_status_rejected_everywhere(tmp_path: Path) -> None:
    store = CacheStore(tmp_path / "c")
    with pytest.raises(ValueError):
        store.put("k" * 64, {"schema_version": "book-ocr-cache/1", "cache_key": "k" * 64, "status": "done"})
    queue = make_queue(tmp_path, FakeTransport())
    with pytest.raises(ValueError):
        queue.quality_report(
            [{"status": "mystery"}], total_retries=0, failures_by_category={}
        )


def test_corrupt_cache_is_reported_not_silently_rerun(tmp_path: Path) -> None:
    transport = FakeTransport()
    queue = make_queue(tmp_path, transport)
    job = make_job(tmp_path)
    key = job.cache_key_value(queue.client.config, queue.client.probe_model())
    corrupt = queue.cache.path_for(key)
    corrupt.write_text("{不是合法 JSON", encoding="utf-8")
    report = queue.run([job])
    page = report["pages"][0]
    assert page["status"] == "failed"
    assert page["error_code"] == "ocr_resume_state_invalid"
    assert page["category"] == "corrupt_cache"
    assert queue.model_call_count == 0  # 损坏缓存不触发模型重跑


# ---------------------------------------------------------------------------
# 队列主流程：成功 / 空响应隔离 / 重试 / 待核
# ---------------------------------------------------------------------------


def test_queue_body_page_ok_blocks_follow_contract(tmp_path: Path) -> None:
    queue = make_queue(tmp_path, FakeTransport())
    job = make_job(tmp_path, 2)
    report = queue.run([job])
    assert report["status"] == "completed"
    page = report["pages"][0]
    assert page["status"] == "ocr_ok"
    assert page["attempts"] == 1
    cached = queue.cache.get(page["cache_key"])
    assert cached is not None
    assert [b["block_id"] for b in cached["blocks"]] == [
        block_id(_SOURCE_ID, 2, 1),
        block_id(_SOURCE_ID, 2, 2),
    ]
    assert all(b["confidence"] is None for b in cached["blocks"])  # 未给置信度留空
    assert cached["blocks"][0]["locator"]["tile_box_px"] == [0, 0, 800, 1000]
    counts = report["quality"]["status_counts"]
    assert sum(counts.values()) == 1 and counts["ocr_ok"] == 1
    assert set(counts) == set(PAGE_STATUSES)


def test_empty_response_page_isolated_others_pass(tmp_path: Path) -> None:
    def responder(n: int):
        # 第 1 页占 n=1；中间页 3 次尝试占 n=2,3,4 持续空响应；第 3 页占 n=5
        if n in (2, 3, 4):
            return 200, {"response": "   \n  "}
        return 200, {"response": "合成行"}

    queue = make_queue(tmp_path, FakeTransport(generate_responder=responder))
    jobs = [make_job(tmp_path, 1), make_job(tmp_path, 2), make_job(tmp_path, 3)]
    report = queue.run(jobs)
    by_page = {p["page_id"]: p for p in report["pages"]}
    assert by_page[page_id(_SOURCE_ID, 1)]["status"] == "ocr_ok"
    mid = by_page[page_id(_SOURCE_ID, 2)]
    assert mid["status"] == "failed"
    assert mid["error_code"] == "ocr_response_invalid"
    assert mid["category"] == "empty_response"
    assert mid["attempts"] == 3  # 首次 + 重试 2 次后隔离
    assert by_page[page_id(_SOURCE_ID, 3)]["status"] == "ocr_ok"
    assert report["quality"]["failures_by_category"]["empty_response"] == 1


def test_retry_recovers_and_exhaustion_isolates(tmp_path: Path) -> None:
    state = {"n": 0}

    def flaky(n: int):
        state["n"] += 1
        if state["n"] <= 2:
            return 500, {"error": "temporary"}
        return 200, {"response": "重试后合成行"}

    queue = make_queue(tmp_path, FakeTransport(generate_responder=flaky))
    report = queue.run([make_job(tmp_path, 1)])
    page = report["pages"][0]
    assert page["status"] == "ocr_ok"
    assert page["attempts"] == 3 and page["retries"] == 2

    always = make_queue(tmp_path / "b", FakeTransport(generate_responder=lambda n: (500, {})))
    report2 = always.run([make_job(tmp_path, 1)])
    page2 = report2["pages"][0]
    assert page2["status"] == "failed"
    assert page2["attempts"] == 3  # 上限：首次 + 2 次重试，不无限重试
    assert page2["error_code"] == "ocr_request_failed"


def test_unreadable_dimensions_require_review(tmp_path: Path) -> None:
    queue = make_queue(
        tmp_path,
        FakeTransport(generate_responder=lambda n: (200, {"response": "标高尺寸【待核】，引线指向不明"})),
    )
    report = queue.run([make_job(tmp_path, 1)])
    page = report["pages"][0]
    assert page["status"] == "review_required"
    cached = queue.cache.get(page["cache_key"])
    assert cached is not None
    assert "needs_review" in cached["blocks"][0]["flags"]
    # 禁止按像素反推尺寸：块内不得出现任何物理尺寸推导字段
    blob = json.dumps(cached["blocks"][0], ensure_ascii=False)
    assert "physical" not in blob.lower() and "推算" not in blob


def test_skipped_job_writes_contract_status(tmp_path: Path) -> None:
    queue = make_queue(tmp_path, FakeTransport())
    job = make_job(tmp_path, 1, skip=True, skip_reason="空白页跳过")
    report = queue.run([job])
    assert report["pages"][0]["status"] == "skipped"
    assert queue.model_call_count == 0


# ---------------------------------------------------------------------------
# 断点恢复 / 取消 / 磁盘不足
# ---------------------------------------------------------------------------


def test_resume_never_recalls_completed_pages(tmp_path: Path) -> None:
    first = make_queue(tmp_path, FakeTransport())
    jobs = [make_job(tmp_path, 1), make_job(tmp_path, 2)]
    first.run(jobs)
    assert first.model_call_count == 2

    second = make_queue(tmp_path, FakeTransport())
    report = second.run(jobs)
    assert second.model_call_count == 0  # 已通过页零重复调用
    assert all(p["resumed"] for p in report["pages"])
    assert all(p["status"] == "ocr_ok" for p in report["pages"])


def test_cancel_mid_batch_pauses_then_resume_completes(tmp_path: Path) -> None:
    calls = {"n": 0}

    def cancel_after_first() -> bool:
        calls["n"] += 1
        return calls["n"] > 1  # 第 1 页检查时未取消，之后取消

    queue = make_queue(tmp_path, FakeTransport(), cancel_check=cancel_after_first)
    jobs = [make_job(tmp_path, 1), make_job(tmp_path, 2), make_job(tmp_path, 3)]
    report = queue.run(jobs)
    assert report["status"] == "paused"
    statuses = [p["status"] for p in report["pages"]]
    assert statuses == ["ocr_ok", "ocr_pending", "ocr_pending"]

    resumed = make_queue(tmp_path, FakeTransport())
    report2 = resumed.run(jobs)
    assert report2["status"] == "completed"
    assert resumed.model_call_count == 2  # 仅补做未完成两页
    assert report2["pages"][0]["resumed"] is True


def test_disk_full_pauses_without_more_model_calls(tmp_path: Path, monkeypatch) -> None:
    queue = make_queue(tmp_path, FakeTransport())

    def raising_put(self, key, payload):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(CacheStore, "put", raising_put)
    jobs = [make_job(tmp_path, 1), make_job(tmp_path, 2)]
    report = queue.run(jobs)
    assert report["status"] == "paused"
    assert report["pages"][0]["status"] == "ocr_pending"
    assert report["pages"][0]["category"] == "disk_full"
    assert report["pages"][1]["status"] == "ocr_pending"
    assert report["quality"]["failures_by_category"]["disk_full"] == 1
    # 第 1 页生成 1 次（落盘失败）后整批暂停，第 2 页不调用模型
    assert queue.model_call_count == 1


# ---------------------------------------------------------------------------
# 解析层：表格 / 续表 / 重复块 / 版式尺寸
# ---------------------------------------------------------------------------


def test_table_parse_footnotes_and_cross_page_rules() -> None:
    raw = "| 项目 | 要求 |\n|---|---|\n| 甲 | 乙 |\n注：本表单位为 mm"
    drafts = parse_ocr_text(raw, "table")
    rows = [d for d in drafts if d["kind"] == "table_row"]
    assert rows[0]["cells"] == ["项目", "要求"]
    assert any(d.get("is_footnote") for d in drafts)

    prev = [{"kind": "table_row", "text": "项目 | 要求", "cells": ["项目", "要求"]}]
    nxt = [{"kind": "table_row", "text": "项目 | 要求", "cells": ["项目", "要求"]}]
    linked = link_cross_page_tables(prev, nxt, prev_units=["mm"], next_units=["mm"], context_match=True)
    assert linked["linked"] is True and len(linked["rows"]) == 2
    unlinked = link_cross_page_tables(prev, nxt, prev_units=["mm"], next_units=["m"], context_match=True)
    assert unlinked["linked"] is False  # 单位不一致不连接
    assert len(unlinked["rows"]) == 1  # 未连接只保留本页行


def test_duplicate_blocks_deduped_only_in_overlap() -> None:
    img = make_image(400, 400)
    t1 = Tile(index=1, box_px=(0, 0, 400, 220), image=img)
    t2 = Tile(index=2, box_px=(0, 180, 400, 400), image=img)
    t3 = Tile(index=3, box_px=(0, 0, 400, 220), image=img)
    dup = {"kind": "paragraph", "text": "重叠区重复行", "confidence": None}
    distinct = {"kind": "paragraph", "text": "别处真实重复行", "confidence": None}
    merged = merge_tile_drafts([
        (t1, [dict(dup, bbox_px=[10, 190, 200, 210])]),
        (t2, [dict(dup, bbox_px=[10, 10, 200, 30])]),
        (t3, [dict(distinct)]),
    ])
    texts = [m["text"] for m in merged]
    assert texts.count("重叠区重复行") == 1  # 相邻重叠去重
    assert texts.count("别处真实重复行") == 1


def test_repeat_text_without_matching_position_is_not_discarded() -> None:
    t1 = Tile(1, (0, 0, 100, 100), None)
    t2 = Tile(2, (0, 80, 100, 180), None)
    t3 = Tile(3, (200, 80, 300, 180), None)
    draft = {"kind": "cell", "text": "合格"}
    upper = dict(draft, bbox_px=[0, 0, 10, 10])
    lower = dict(draft, bbox_px=[0, 80, 10, 90])
    # 同片两个相同标记保留；仅第二片上部与第一片下部完全重合。
    items = merge_tile_drafts([(t1, [upper, lower]), (t2, [upper, lower]), (t3, [upper])])
    assert [item["page_bbox_px"] for item in items] == [
        [0, 0, 10, 10], [0, 80, 10, 90], [0, 160, 10, 170], [200, 80, 210, 90],
    ]
    for box in (None, [-1, 0, 10, 20], [0, 0, 200, 200], "invalid"):
        unknown = dict(draft, bbox_px=box)
        assert len(merge_tile_drafts([(t1, [unknown, unknown]), (t2, [unknown])])) == 3


def test_repeated_cells_keep_their_locators_in_cached_output(tmp_path: Path) -> None:
    boxes = [[0, 0, 10, 10], [0, 80, 10, 90]]
    raw = json.dumps({"blocks": [
        {"kind": "cell", "text": "合格", "bbox_px": box} for box in boxes
    ]})
    queue = make_queue(tmp_path, FakeTransport(lambda _: (200, {"response": raw})))
    page = queue.run([make_job(tmp_path)])["pages"][0]
    blocks = queue.cache.get(page["cache_key"])["blocks"]
    assert [b["text"] for b in blocks] == ["合格", "合格"]
    assert [b["locator"]["page_bbox_px"] for b in blocks] == boxes


def test_queue_uses_current_model_template_and_rotation(tmp_path: Path) -> None:
    class VersionedTransport(FakeTransport):
        digest = "a" * 64
        template = "A"

        def __call__(self, method, path, body, timeout):
            status, data = super().__call__(method, path, body, timeout)
            if path == "/api/tags":
                data["models"][0]["digest"] = self.digest
            elif path == "/api/show":
                data["template"] = self.template
            return status, data

    transport = VersionedTransport()
    queue = make_queue(tmp_path, transport)
    job = make_job(tmp_path)
    keys = set()
    for digest, template, rotation in [
        ("a" * 64, "A", 0), ("a" * 63 + "b", "A", 0),
        ("a" * 63 + "b", "B", 0), ("a" * 63 + "b", "B", 90),
    ]:
        transport.digest = digest
        transport.template = template
        job.rotation = rotation
        page = queue.run([job])["pages"][0]
        keys.add(page["cache_key"])
        payload = queue.cache.get(page["cache_key"])
        assert payload["model_digest"] == digest
        assert payload["template_sha256"] == hashlib.sha256(template.encode()).hexdigest()
        assert payload["rotation"] == rotation
        assert queue.run([job])["pages"][0]["resumed"] is True
    assert len(keys) == 4
    assert transport._gen_no == 4


def test_resume_revalidates_source_even_when_cache_exists(tmp_path: Path, monkeypatch, capsys) -> None:
    from scripts import book_ocr_ingest as cli

    pdf = tmp_path / "source.pdf"
    make_image().save(pdf, "PDF", resolution=150)
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    job = PageJob(page_id(_SOURCE_ID, 1), 1, _SOURCE_ID, digest,
                  pdf_path=pdf, rotation=90, render=RenderParams(dpi=150))
    args = cli.build_parser().parse_args(["resume", "--work-dir", str(tmp_path)])
    cli._save_plan(tmp_path, [job], args)
    transport = FakeTransport()
    client = make_client(transport)
    monkeypatch.setattr(cli, "_client", lambda args: client)
    assert cli._cmd_resume(args) == 0
    assert json.loads(capsys.readouterr().out)["model_call_count"] == 1
    key = job.cache_key_value(client.config, client.probe_model())
    assert cli._queue(args, client).cache.get(key)["rotation"] == 90
    assert cli._cmd_resume(args) == 0
    assert json.loads(capsys.readouterr().out)["model_call_count"] == 0
    pdf.write_bytes(b"replaced")
    assert cli._cmd_resume(args) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["pages"][0]["error_code"] == "ocr_resume_state_invalid"
    assert report["model_call_count"] == 0
    assert transport._gen_no == 1


def test_tiling_covers_double_page_double_column_and_fold_shapes() -> None:
    params = RenderParams(max_pixels=200_000)  # 小预算强制分块
    for width, height in ((2000, 1000), (1000, 2000), (3000, 1200), (700, 2600)):
        boxes = tile_boxes(width, height, params)
        assert boxes, (width, height)
        min_x = min(b[0] for b in boxes)
        min_y = min(b[1] for b in boxes)
        max_x = max(b[2] for b in boxes)
        max_y = max(b[3] for b in boxes)
        assert (min_x, min_y, max_x, max_y) == (0, 0, width, height)
        assert all((b[2] - b[0]) * (b[3] - b[1]) <= params.max_pixels * 1.05 for b in boxes)
    assert tile_boxes(100, 100, RenderParams(max_pixels=10**9)) == [(0, 0, 100, 100)]
    tiles = split_image_tiles(make_image(1200, 800), RenderParams(max_pixels=200_000))
    assert all(t.image is not None for t in tiles)
    # 旋转规范化：90 度后宽高互换，块坐标仍在新图范围内
    rotated = normalize_rotation(make_image(400, 200), 90)
    assert (rotated.width, rotated.height) == (200, 400)
    with pytest.raises(ValueError):
        normalize_rotation(make_image(10, 10), 45)


def test_json_output_blocks_parse() -> None:
    raw = json.dumps(
        {"blocks": [{"kind": "caption", "text": "图 1 合成节点图"}, {"kind": "formula", "text": "$a+b=c$"}]},
        ensure_ascii=False,
    )
    drafts = parse_ocr_text(raw, "body")
    assert [d["kind"] for d in drafts] == ["caption", "formula"]
    assert all(d["confidence"] is None for d in drafts)


# ---------------------------------------------------------------------------
# 合成 PDF 渲染（无真实资料）
# ---------------------------------------------------------------------------


def test_synthetic_pdf_page_renders(tmp_path: Path) -> None:
    pytest.importorskip("pypdfium2")
    pytest.importorskip("PIL")
    pdf = tmp_path / "synthetic.pdf"
    make_image(800, 1000).save(pdf, "PDF", resolution=150.0)
    image, meta = render_pdf_page_image(pdf, 1, dpi=150)
    assert meta["dpi"] == 150 and meta["width_px"] > 0 and meta["height_px"] > 0
    assert image.width == meta["width_px"]
    with pytest.raises(BookOcrError) as ei:
        render_pdf_page_image(pdf, 99, dpi=150)
    assert ei.value.code == "book_page_unreadable"


# ---------------------------------------------------------------------------
# 真实 Ollama 四页试点（私有结果，不写真实文本断言）
# ---------------------------------------------------------------------------


def _real_books_config() -> Path | None:
    override = os.environ.get("TB_BOOKS_CONFIG")
    if override:
        p = Path(override).expanduser()
        return p if p.is_file() else None
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    candidate = base / "TenderBlueprint" / "reference-library-books.json"
    return candidate if candidate.is_file() else None


_REAL_CONFIG = _real_books_config()
_REAL_MODEL_OK = False
if _REAL_CONFIG is not None:
    try:
        _probe = OllamaClient(
            OllamaConfig(connect_timeout=3.0, read_timeout=10.0)
        )
        _probe.probe_model()
        _REAL_MODEL_OK = True
    except Exception:  # noqa: BLE001 - 探测失败即 skip，不假成功
        _REAL_MODEL_OK = False


@pytest.mark.real_ocr
@pytest.mark.skipif(
    _REAL_CONFIG is None or not _REAL_MODEL_OK,
    reason="真实书籍配置缺失或本地 Ollama 模型不可达，跳过真实 OCR（不以 mock 冒充）",
)
def test_real_ollama_four_page_pilot_structural(tmp_path: Path) -> None:
    """每根 1 页真实识别：仅断言契约结构与脱敏计数，文本只留私有区。"""
    from tenderblueprint.reflib.config import load_config

    cfg, _ = load_config(_REAL_CONFIG)
    assert _REAL_CONFIG is not None
    work_dir = Path(
        os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
    ) / "TenderBlueprint" / "book-workspace" / "s29" / "pytest-real"
    client = OllamaClient(OllamaConfig(connect_timeout=10.0, read_timeout=900.0))
    info = client.probe_model()
    assert info.has_vision

    from tenderblueprint.distill.book_contracts import book_source_id as _bsid
    from tenderblueprint.ingest.indexer import sha256_file as _sha

    def first_text_pdf_page(root_path: Path) -> tuple[Path, int] | None:
        pytest.importorskip("pypdfium2")
        from pypdf import PdfReader

        for pdf in sorted(root_path.glob("*.pdf")):
            try:
                reader = PdfReader(str(pdf))
                if reader.is_encrypted:
                    continue
                for idx in range(min(len(reader.pages), 80)):
                    try:
                        text = reader.pages[idx].extract_text() or ""
                    except Exception:  # noqa: BLE001
                        continue
                    if sum(1 for ch in text if ch.isalnum()) >= 80:
                        return pdf, idx + 1
            except Exception:  # noqa: BLE001
                continue
        return None

    jobs: list[PageJob] = []
    for root in cfg.enabled_roots():
        picked = first_text_pdf_page(Path(root.path).expanduser())
        if picked is None:
            continue
        pdf, page_no = picked
        digest = _sha(pdf)
        sid = _bsid(digest)
        jobs.append(
            PageJob(
                page_id_value=page_id(sid, page_no),
                page_no=page_no,
                source_id=sid,
                file_sha256=digest,
                task_type="body",
                region="full",
                pdf_path=pdf.resolve(),
                render=RenderParams(dpi=200),
            )
        )
    assert len(jobs) == 4  # 四根各 1 页（配置存在时必须齐全，否则显式失败）

    queue = OcrQueue(client, cache_dir=work_dir / "cache", state_path=work_dir / "state.json")
    report = queue.run(jobs)
    assert report["status"] in ("completed", "paused")
    for page in report["pages"]:
        assert page["status"] in PAGE_STATUSES
        if page["status"] in ("ocr_ok", "review_required"):
            cached = queue.cache.get(str(page["cache_key"]))
            assert cached is not None and cached["blocks"]
            # 只计数与形状，不断言任何真实文字内容
            assert sum(len(b.get("text") or "") for b in cached["blocks"]) > 0
    assert report["quality"]["status_counts"]["ocr_ok"] + report["quality"]["status_counts"]["review_required"] >= 1
    assert hashlib.sha256(_REAL_CONFIG.read_bytes()).hexdigest()  # 配置可读（不回显内容）
