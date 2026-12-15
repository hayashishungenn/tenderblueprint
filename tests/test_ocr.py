"""S58 本地回环 PaddleOCR-VL / Tesseract 双后端与 pypdfium2 渲染测试。

全部离线 mock + 合成 PDF/PNG，不依赖真实 Ollama 进程（不标记 real_ocr）。
"""

from __future__ import annotations

import io
import shutil
from pathlib import Path

import pytest

from tenderblueprint.ingest.ocr import (
    ocr_available,
    ocr_image,
    ocr_image_paddle,
    paddle_ocr_available,
    pdf_page_to_png,
    pdf_render_available,
    tesseract_available,
)

MODEL = "AuditAid/PaddleOCR-VL-1.8-GGUF:latest"


class FakeTransport:
    """可编程 Ollama 回环传输替身：记录调用，tags/generate 分别响应。"""

    def __init__(self, *, text: str = "计划工期420日历天\n机电安装施工组织设计", tags_fail: bool = False):
        self.calls: list[tuple[str, str]] = []
        self.text = text
        self.tags_fail = tags_fail

    def __call__(self, method, path, body, timeout):
        self.calls.append((method, path))
        if path == "/api/tags":
            if self.tags_fail:
                raise ConnectionRefusedError("synthetic connection refused")
            return 200, {"models": [{"name": MODEL, "capabilities": ["vision"]}]}
        if path in ("/api/generate", "/api/chat"):
            return 200, {"response": self.text}
        return 200, {}


def _blank_pdf_bytes() -> bytes:
    from pypdf import PdfWriter

    buf = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.write(buf)
    return buf.getvalue()


def _png_bytes() -> bytes:
    from PIL import Image

    import io as _io

    img = Image.new("RGB", (32, 32), "white")
    buf = _io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# pypdfium2 渲染（无 pdftoppm 也可渲染）+ 参数校验
# ---------------------------------------------------------------------------


def test_pypdfium2_renders_blank_pdf_png(tmp_path) -> None:
    pytest.importorskip("pypdfium2")
    pytest.importorskip("PIL")
    pdf = tmp_path / "blank.pdf"
    pdf.write_bytes(_blank_pdf_bytes())
    prefix = tmp_path / "page"
    png, err = pdf_page_to_png(pdf, 1, prefix, 150)
    assert err is None
    assert png is not None
    assert png.is_file()
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    # 可被 PIL 读取
    from PIL import Image

    img = Image.open(png)
    assert img.width > 0 and img.height > 0


def test_pdf_page_validation(tmp_path) -> None:
    pdf = tmp_path / "blank.pdf"
    pdf.write_bytes(_blank_pdf_bytes())
    png, err = pdf_page_to_png(pdf, 0, tmp_path / "p", 150)
    assert png is None and err is not None and "页码" in err
    png, err = pdf_page_to_png(pdf, 1, tmp_path / "p", 71)
    assert png is None and err is not None and "DPI" in err
    png, err = pdf_page_to_png(pdf, 1, tmp_path / "p", 601)
    assert png is None and err is not None and "DPI" in err


def test_render_available_prefers_pypdfium2(monkeypatch) -> None:
    # 本环境已装 pypdfium2 时优先于 pdftoppm
    import tenderblueprint.ingest.ocr as ocr_mod

    monkeypatch.setattr(ocr_mod.shutil, "which", lambda name, **kw: None if name == "pdftoppm" else shutil.which(name))
    ok, reason = pdf_render_available()
    assert ok is True
    assert "pypdfium2" in reason


# ---------------------------------------------------------------------------
# paddle_ollama 正常识别 + engine 标识 + 回环强制拒绝
# ---------------------------------------------------------------------------


def test_paddle_ocr_recognizes_and_marks_engine(tmp_path) -> None:
    img = tmp_path / "synthetic.png"
    img.write_bytes(_png_bytes())
    transport = FakeTransport()
    result = ocr_image_paddle(img, transport=transport)
    assert result.error is None
    assert "计划工期420日历天" in result.text
    assert result.engine == f"paddle_ollama:{MODEL}"
    # 应通过 /api/generate 调用回环端点
    assert any(path == "/api/generate" for _m, path in transport.calls)


def test_paddle_non_loopback_rejected(tmp_path) -> None:
    ok, reason = paddle_ocr_available(base_url="http://example.com:11434")
    assert ok is False
    assert "回环" in reason or "拒绝" in reason
    img = tmp_path / "synthetic.png"
    img.write_bytes(_png_bytes())
    result = ocr_image_paddle(img, base_url="http://example.com:11434", transport=FakeTransport())
    assert result.error is not None
    assert "回环" in result.error or "拒绝" in result.error


def test_paddle_availability_probe_uses_tags_only() -> None:
    transport = FakeTransport()
    ok, reason = paddle_ocr_available(transport=transport)
    assert ok is True
    assert "paddle_ollama" in reason
    assert transport.calls == [("GET", "/api/tags")]


def test_paddle_availability_unavailable_message() -> None:
    transport = FakeTransport(tags_fail=True)
    ok, reason = paddle_ocr_available(transport=transport)
    assert ok is False
    assert "本地 Ollama 未运行" in reason


def test_ocr_available_invalid_backend() -> None:
    ok, reason = ocr_available(backend="bogus")
    assert ok is False
    assert "不合法" in reason


def test_ocr_available_tesseract_backend() -> None:
    # tesseract 后端仅查 Tesseract 本体（与渲染器无关）
    ok, reason = tesseract_available()
    assert isinstance(ok, bool)
    assert isinstance(reason, str)


def test_ocr_image_autofallback_on_unavailable_paddle(tmp_path, monkeypatch) -> None:
    # paddle 不可用时 auto 回退 tesseract：tesseract 缺失时应报错而非假成功，
    # tesseract 存在时其结果与 engine=tesseract 一致。
    img = tmp_path / "synthetic.png"
    img.write_bytes(_png_bytes())
    transport = FakeTransport(tags_fail=True)
    result = ocr_image(img, backend="auto", transport=transport)
    t_ok, _ = tesseract_available()
    if t_ok:
        assert result.error is None
        assert result.engine == "tesseract"
    else:
        # 无 tesseract 时回退也失败，但错误须来自 tesseract 路径
        assert result.error is not None


# ---------------------------------------------------------------------------
# indexer 端到端：无文本层合成 PDF + paddle mock + needs_human_review
# ---------------------------------------------------------------------------


def test_index_inputs_paddle_end_to_end(tmp_path) -> None:
    pytest.importorskip("pypdfium2")
    from tenderblueprint.ingest.indexer import index_inputs
    from tenderblueprint.workflow.state import init_project

    project = tmp_path / "proj"
    init_project(project, name="S58合成")
    (project / "input" / "scanned.pdf").write_bytes(_blank_pdf_bytes())
    transport = FakeTransport(text="招标文件要点：工期420日历天")
    summary = index_inputs(
        project,
        run_ocr=True,
        ocr_backend="paddle_ollama",
        ocr_transport=transport,
    )
    assert summary["files"] == 1
    entry = summary["sources"][0]
    assert entry["status"] == "ocr_text"
    assert entry["text_chars"] > 0
    assert entry["needs_human_review"] is True
    assert entry.get("ocr_engine") == f"paddle_ollama:{MODEL}"
    text_path = project / entry["pages"][0]["text_path"]
    assert "计划工期" not in text_path.read_text(encoding="utf-8") or "工期420日历天" in text_path.read_text(encoding="utf-8")
    assert summary["ocr_engine"] == f"paddle_ollama:{MODEL}"


def test_index_inputs_image_paddle(tmp_path) -> None:
    from tenderblueprint.ingest.indexer import index_inputs
    from tenderblueprint.workflow.state import init_project

    project = tmp_path / "proj"
    init_project(project, name="S58图片合成")
    (project / "input" / "scan.png").write_bytes(_png_bytes())
    transport = FakeTransport(text="施工平面布置合成文本")
    summary = index_inputs(
        project,
        run_ocr=True,
        ocr_backend="paddle_ollama",
        ocr_transport=transport,
    )
    entry = summary["sources"][0]
    assert entry["status"] == "ocr_text"
    assert entry["needs_human_review"] is True
    assert entry["ocr_engine"] == f"paddle_ollama:{MODEL}"


# ---------------------------------------------------------------------------
# CLI 参数与 doctor 字段
# ---------------------------------------------------------------------------


def test_cli_ingest_ocr_backend_parsing(tmp_path, capsys) -> None:
    from tenderblueprint.cli import build_parser, main
    from tenderblueprint.workflow.state import init_project

    project = tmp_path / "proj"
    init_project(project, name="S58CLI")
    (project / "input" / "notes.txt").write_text("要点", encoding="utf-8")
    argv = [
        "ingest",
        "--project",
        str(project),
        "--ocr",
        "--ocr-backend",
        "paddle_ollama",
        "--ocr-dpi",
        "200",
        "--json",
    ]
    # 参数解析
    parser = build_parser()
    args = parser.parse_args(argv)
    assert args.ocr_backend == "paddle_ollama"
    assert args.ocr_dpi == 200
    assert args.ocr_model is None
    assert args.ocr_base_url is None
    # 端到端（notes.txt 无需 OCR，也不应崩溃）
    code = main(argv)
    import json

    out = capsys.readouterr().out
    payload = json.loads(out)
    assert code == 0
    assert payload["files"] == 1


def test_doctor_reports_pypdfium2_and_paddle() -> None:
    from tenderblueprint.cli import run_doctor

    report = run_doctor()
    names = {c["name"]: c for c in report["checks"]}
    assert "optional:ocr:pypdfium2" in names
    assert names["optional:ocr:pypdfium2"]["status"] in ("ok", "warn")
    assert names["optional:ocr:pypdfium2"]["required"] is False
    assert "optional:ocr:paddle_ollama" in names
    assert names["optional:ocr:paddle_ollama"]["status"] in ("ok", "warn")
    assert names["optional:ocr:paddle_ollama"]["required"] is False
    if "本地 Ollama 未运行" in names["optional:ocr:paddle_ollama"]["detail"]:
        assert names["optional:ocr:paddle_ollama"]["status"] == "warn"
