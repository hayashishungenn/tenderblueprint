"""S22e 回归测试：矩阵先算后写/评分来源阻断、distill 不可信输入上限、source 旁路。

全部合成数据（tmp_path 内现场生成），不读取真实资料根，不联网。
"""

from __future__ import annotations

import hashlib
import json
import sys
import types
from pathlib import Path

import pytest

from tenderblueprint.distill import sources as sources_module
from tenderblueprint.distill.sources import DistillError, register_source
from tenderblueprint.ingest import sheets as sheets_module
from tenderblueprint.requirements.matrix import MatrixError, build_response_matrix
from tenderblueprint.workflow.state import init_project


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _source_entry(source_id: str, status: str = "registered") -> dict:
    return {
        "source_id": source_id,
        "path": "input/tender.txt",
        "type": "txt",
        "sha256": hashlib.sha256(source_id.encode("utf-8")).hexdigest(),
        "status": status,
    }


def _make_matrix_project(tmp_path: Path) -> Path:
    """要求与评分项分别引用不同证据/来源，便于只让评分项来源失效。"""
    init_project(tmp_path, name="S22e 矩阵合成项目")
    _write_json(
        tmp_path / "data" / "sources.json",
        [_source_entry("src-req"), _source_entry("src-crit")],
    )
    _write_json(
        tmp_path / "data" / "evidence.json",
        [
            {"evidence_id": "ev-req", "source_id": "src-req", "locator": {"page": 1}, "review_status": "verified"},
            {"evidence_id": "ev-crit", "source_id": "src-crit", "locator": {"page": 2}, "review_status": "verified"},
        ],
    )
    _write_json(
        tmp_path / "data" / "requirements.json",
        [
            {
                "req_id": "req-1",
                "text": "提供施工组织设计",
                "category": "MAND",
                "mandatory": True,
                "applicability": "applicable",
                "status": "verified",
                "evidence_ids": ["ev-req"],
                "target_section": "第1章",
            }
        ],
    )
    _write_json(
        tmp_path / "data" / "criteria.json",
        [
            {
                "criterion_id": "crit-1",
                "rule_text": "施工组织设计完整性",
                "max_score": 10,
                "kind": "subjective",
                "status": "scored",
                "evidence_ids": ["ev-crit"],
            }
        ],
    )
    _write_json(
        tmp_path / "data" / "content_blocks.json",
        [
            {
                "block_id": "block-1",
                "chapter": "第1章",
                "requirement_ids": ["req-1"],
                "criterion_ids": ["crit-1"],
                "status": "reviewed",
            }
        ],
    )
    return tmp_path


def test_matrix_bad_requirements_preserves_previous_artifacts(tmp_path) -> None:
    """坏 requirements.json 时旧 response-matrix/coverage/csv 保留（P2-4）。"""
    project = _make_matrix_project(tmp_path)
    build_response_matrix(project)
    names = ("response-matrix.json", "response-matrix.csv", "coverage.json")
    before = {name: (project / "analysis" / name).read_bytes() for name in names}
    before_listing = sorted(p.name for p in (project / "analysis").iterdir())

    (project / "data" / "requirements.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(MatrixError) as exc:
        build_response_matrix(project)
    assert exc.value.code == "invalid_json"

    for name, content in before.items():
        assert (project / "analysis" / name).read_bytes() == content, name
    # 无临时半成品残留
    assert sorted(p.name for p in (project / "analysis").iterdir()) == before_listing


def test_criterion_source_missing_blocks_and_drops_coverage(tmp_path) -> None:
    """评分项来源删除后 blockers=True 且 criteria 覆盖下降（P2-4）。"""
    project = _make_matrix_project(tmp_path)
    before = build_response_matrix(project)
    assert before["summary"]["blockers"] is False
    assert before["summary"]["criteria_coverage"] == 1.0
    assert before["summary"]["criteria_covered"] == 1

    # 只删除评分项证据的来源登记（要求侧来源保持可用）。
    _write_json(project / "data" / "sources.json", [_source_entry("src-req")])
    after = build_response_matrix(project)
    summary = after["summary"]
    assert summary["blockers"] is True
    assert summary["criteria_covered"] == 0
    assert summary["criteria_coverage"] == 0.0
    # 要求侧仍覆盖（失效隔离在评分项）
    assert summary["mandatory_covered"] == 1
    issue = next(i for i in after["issues"] if i["code"] == "criterion_evidence_source_missing")
    assert issue["severity"] == "error"
    assert issue["criterion_id"] == "crit-1"
    assert issue["evidence_ids"] == ["ev-crit"]
    assert after["evidence_source_missing"] == ["ev-crit"]


def test_register_source_too_large(tmp_path, monkeypatch) -> None:
    """register_source 超限在哈希前抛 source_too_large（P2-6）。"""
    assert sources_module.MAX_SOURCE_SIZE_BYTES == 256 * 1024 * 1024
    monkeypatch.setattr(sources_module, "MAX_SOURCE_SIZE_BYTES", 10)
    target = tmp_path / "big.docx"
    target.write_bytes(b"x" * 100)
    with pytest.raises(DistillError) as exc:
        register_source(target, root=tmp_path)
    assert exc.value.code == "source_too_large"
    assert exc.value.details["size"] == 100
    assert exc.value.details["size_limit"] == 10


def _make_simple_docx(path: Path) -> Path:
    docx = pytest.importorskip("docx")
    document = docx.Document()
    document.add_heading("第一章 工程概况", level=1)
    document.add_paragraph("正常段落文本。")
    document.save(str(path))
    return path


def test_forged_source_rejected_by_extract_docx(tmp_path) -> None:
    """直调 extract_docx 传伪造 source 被拒（P2-7）。"""
    pytest.importorskip("docx")
    target = _make_simple_docx(tmp_path / "real.docx")
    legitimate = register_source(target, root=tmp_path)

    from tenderblueprint.distill.docx import extract_docx

    # 合法记录（经登记）可正常提取，不改变既有调用方式。
    ok = extract_docx(target, root=tmp_path, source=dict(legitimate))
    assert ok["status"] == "ok"

    # 伪造 sha256 / source_id
    forged_sha = dict(legitimate)
    forged_sha["sha256"] = "0" * 64
    forged_sha["source_id"] = "dst-000000000000"
    with pytest.raises(DistillError) as exc:
        extract_docx(target, root=tmp_path, source=forged_sha)
    assert exc.value.code == "source_mismatch"

    # 伪造 path（指向另一文件，sha 仍为真文件哈希）
    other = tmp_path / "other.docx"
    other.write_bytes(b"other bytes")
    forged_path = dict(legitimate)
    forged_path["path"] = str(other)
    with pytest.raises(DistillError) as exc2:
        extract_docx(target, root=tmp_path, source=forged_path)
    assert exc2.value.code == "source_mismatch"


def test_docx_malformed_outline_and_gridspan_do_not_crash(tmp_path) -> None:
    """畸形 outlineLvl/gridSpan 降级，不崩整篇（P2-6）。"""
    docx = pytest.importorskip("docx")
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    document = docx.Document()
    para = document.add_paragraph("畸形大纲段落应保留")
    ppr = para._p.get_or_add_pPr()
    ppr.append(parse_xml(f'<w:outlineLvl {nsdecls("w")} w:val="not-a-number"/>'))
    document.add_heading("正常标题", level=1)

    table = document.add_table(rows=1, cols=1)
    cell = table.cell(0, 0)
    cell.text = "格子文本"
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_pr.append(parse_xml(f'<w:gridSpan {nsdecls("w")} w:val="bad-span"/>'))

    target = tmp_path / "malformed.docx"
    document.save(str(target))

    from tenderblueprint.distill.docx import extract_docx

    result = extract_docx(target, root=tmp_path)
    assert result["status"] == "ok"
    texts = [b["text"] for b in result["blocks"]]
    assert any("畸形大纲段落应保留" in t for t in texts)
    rows = [b for b in result["blocks"] if b["kind"] == "table_row"]
    assert rows and rows[0]["cells"][0]["grid_span"] == 1


def _make_huge_merge_xlsx(path: Path) -> Path:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "清单"
    ws["A1"] = "合并标题"
    ws.merge_cells("A1:J200")  # 10 列 × 200 行 = 2000 格
    ws["A201"] = "表尾"
    wb.save(str(path))
    wb.close()
    return path


def test_xlsx_huge_merged_range_not_expanded_distill(tmp_path, monkeypatch) -> None:
    """distill XLSX 巨型合并区不展开、显式 truncated（P2-6）。"""
    pytest.importorskip("openpyxl")
    monkeypatch.setattr(sheets_module, "MERGED_RANGE_CELL_LIMIT", 10)
    target = _make_huge_merge_xlsx(tmp_path / "huge.xlsx")

    from tenderblueprint.distill.xlsx import extract_xlsx

    result = extract_xlsx(target, root=tmp_path)
    assert result["status"] == "ok"
    sheet = result["summary"]["sheets"][0]
    assert sheet["truncated"] is True
    assert sheet["merged_truncated"] is True
    assert result["summary"]["truncated_sheets"] == 1
    entry = sheet["merged_ranges"][0]
    assert entry["range"] == "A1:J200"
    assert entry["truncated"] is True
    assert entry["area"] == 2000
    coords = [b["locator"]["coordinate"] for b in result["blocks"]]
    assert "A1" in coords
    # 被覆盖格未逐格展开（抽查远端坐标不存在、无 merged_covered 块）
    assert "J200" not in coords
    assert "B1" not in coords
    assert not any("merged_covered" in b["flags"] for b in result["blocks"])
    assert result["summary"]["cells"] < 100


def test_xlsx_huge_merged_range_not_expanded_ingest(tmp_path, monkeypatch) -> None:
    """ingest _extract_sheet 同口径：超限合并区先限幅再展开（P2-6）。"""
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.utils import get_column_letter

    monkeypatch.setattr(sheets_module, "MERGED_RANGE_CELL_LIMIT", 10)
    target = _make_huge_merge_xlsx(tmp_path / "huge.xlsx")
    book = openpyxl.load_workbook(str(target))
    try:
        sheet = sheets_module._extract_sheet(book["清单"], book["清单"], get_column_letter)
    finally:
        book.close()
    assert sheet["truncated"] is True
    assert sheet["merged_truncated"] is True
    assert sheet["merged_ranges"][0]["truncated"] is True
    coords = {r["coordinate"] for r in sheet["rows"]}
    assert "A1" in coords
    assert "J200" not in coords
    assert "B1" not in coords


class _FakePdfPage:
    def __init__(self, words=None, *, explode_words=False, explode_images=False):
        self.width = 595
        self.height = 842
        self._words = words or []
        self._explode_words = explode_words
        self._explode_images = explode_images

    def extract_words(self, **kwargs):  # noqa: ANN204 - 镜像 pdfplumber 接口
        if self._explode_words:
            raise RuntimeError("合成单页提取失败")
        return list(self._words)

    @property
    def images(self):
        if self._explode_images:
            raise RuntimeError("合成图片提取失败")
        return []


def test_pdf_single_page_extract_failed_flag(tmp_path, monkeypatch) -> None:
    """PDF 单页异常独立 flag extract_failed，不复用 no_text_layer（P2-6）。"""
    pytest.importorskip("pypdf")
    from pypdf import PdfWriter

    target = tmp_path / "fake.pdf"
    writer = PdfWriter()
    for _ in range(3):
        writer.add_blank_page(width=595, height=842)
    with target.open("wb") as fh:
        writer.write(fh)

    word = {"text": "Readable", "x0": 72, "x1": 140, "top": 100, "bottom": 112}
    fake_pdf = types.SimpleNamespace(
        pages=[
            _FakePdfPage(words=[word]),
            _FakePdfPage(explode_words=True),
            _FakePdfPage(words=[], explode_images=True),
        ]
    )
    fake_module = types.SimpleNamespace(open=lambda _path: _FakeContext(fake_pdf))
    monkeypatch.setitem(sys.modules, "pdfplumber", fake_module)

    from tenderblueprint.distill.pdf import extract_pdf

    result = extract_pdf(target, root=tmp_path)
    assert result["status"] == "ok"
    assert result["summary"]["extract_failed_pages"] == [2]
    assert result["summary"]["image_extract_failed_pages"] == [3]
    by_page = {b["locator"].get("page"): b for b in result["blocks"] if b["kind"] == "page"}
    assert "extract_failed" in by_page[2]["flags"]
    assert "no_text_layer" not in by_page[2]["flags"]
    # 第3页无词但非提取异常（图片异常），仍保留 no_text_layer 并显式标记图片失败
    assert "no_text_layer" in by_page[3]["flags"]
    assert "image_extract_failed" in by_page[3]["flags"]


class _FakeContext:
    def __init__(self, pdf):
        self._pdf = pdf

    def __enter__(self):
        return self._pdf

    def __exit__(self, *args):
        return False
