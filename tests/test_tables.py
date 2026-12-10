"""PDF 表格结构抽取测试：框线/文本策略、合并单元格、跨页合并、评分候选、
后端缺失、加密跳过、确定性与 CLI 集成。样本全部由 typst CLI 现场生成。"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.cli import OPTIONAL_MODULES, main, run_doctor
from tenderblueprint.ingest import tables as tables_module
from tenderblueprint.ingest.indexer import index_inputs
from tenderblueprint.ingest.tables import TableExtractionError, extract_tables
from tenderblueprint.workflow.state import init_project

needs_typst = pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")
needs_pdfplumber = pytest.mark.skipif(
    importlib.util.find_spec("pdfplumber") is None,
    reason="需要 pdfplumber（extra: tables）",
)

TYPST_HEAD = (
    '#set page(paper: "a4", margin: 1.2cm)\n'
    '#set text(font: ("SimSun", "Source Han Sans"), size: 10pt, lang: "zh")\n'
    "#set table(stroke: 0.5pt)\n"
)


def make_project(tmp_path: Path) -> Path:
    init_project(tmp_path, name="表格测试")
    return tmp_path


def compile_pdf(project: Path, body: str, pdf_name: str = "tender.pdf") -> Path:
    typ = project / "build" / "gen.typ"
    typ.parent.mkdir(parents=True, exist_ok=True)
    typ.write_text(TYPST_HEAD + body, encoding="utf-8")
    out = project / "input" / pdf_name
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["typst", "compile", str(typ), str(out)],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return out


def compile_and_index(project: Path, body: str, pdf_name: str = "tender.pdf") -> Path:
    out = compile_pdf(project, body, pdf_name)
    index_inputs(project)
    return out


def row_texts(table: dict) -> list[list[str]]:
    return [[cell["text"] for cell in row] for row in table["rows"]]


def all_texts(table: dict) -> list[str]:
    return [cell["text"] for row in table["rows"] for cell in row]


BASIC_BODY = (
    "#table(columns: (30mm, 40mm, 30mm), "
    "table.header([编号], [名称], [单位]), "
    "[001], [冷冻水管道], [m], "
    "[002], [阀门], [个])\n"
)


@needs_typst
@needs_pdfplumber
def test_single_page_lined_table(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_and_index(project, BASIC_BODY)

    report = extract_tables(project)

    assert report["status"] == "ok"
    assert report["errors"] == []
    assert report["backend_version"]
    summary = report["summary"]
    assert summary["tables"] == 1
    assert summary["logical_tables"] == 1
    assert summary["merged"] == 0
    assert summary["scoring_candidates"] == 0

    table = report["tables"][0]
    assert table["page"] == 1
    assert table["row_count"] == 3
    assert table["column_count"] == 3
    assert table["header_text"] == ["编号", "名称", "单位"]
    assert row_texts(table) == [
        ["编号", "名称", "单位"],
        ["001", "冷冻水管道", "m"],
        ["002", "阀门", "个"],
    ]
    assert table["scoring_table"] is False
    assert table["structure_confidence"] == "high"
    assert table["needs_review"] is False

    bbox = table["bbox"]
    assert set(bbox) == {"x0", "top", "x1", "bottom"}
    assert bbox["x1"] > bbox["x0"]
    assert bbox["bottom"] > bbox["top"]
    for row in table["rows"]:
        for cell in row:
            cell_bbox = cell["bbox"]
            assert cell_bbox["x1"] > cell_bbox["x0"]
            assert cell_bbox["bottom"] > cell_bbox["top"]
            assert cell["row_span"] == 1
            assert cell["col_span"] == 1

    written = json.loads(
        (project / "analysis" / "tables" / "index.json").read_text(encoding="utf-8")
    )
    assert written["summary"] == summary
    assert written["tables"][0]["table_id"] == table["table_id"]


@needs_typst
@needs_pdfplumber
def test_merged_cells_colspan_and_rowspan(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_and_index(
        project,
        "#table(columns: (30mm, 40mm, 30mm), "
        "table.header([编号], [名称], [单位]), "
        "table.cell(colspan: 2)[合并名称], [m], "
        "[001], table.cell(rowspan: 2)[纵向名称], [x], "
        "[002], [y])\n",
    )

    report = extract_tables(project)
    assert report["summary"]["tables"] == 1
    table = report["tables"][0]
    assert table["row_count"] == 4
    assert table["column_count"] == 3

    # 合并原点的文本只出现一次，占位格文本为空
    texts = all_texts(table)
    assert texts.count("合并名称") == 1
    assert texts.count("纵向名称") == 1

    colspan_origin = table["rows"][1][0]
    assert colspan_origin["text"] == "合并名称"
    assert colspan_origin["col_span"] == 2
    assert colspan_origin["row_span"] == 1
    covered = table["rows"][1][1]
    assert covered["text"] == ""
    assert covered["covered_by"] == [1, 0]

    rowspan_origin = table["rows"][2][1]
    assert rowspan_origin["text"] == "纵向名称"
    assert rowspan_origin["row_span"] == 2
    assert rowspan_origin["col_span"] == 1
    covered2 = table["rows"][3][1]
    assert covered2["text"] == ""
    assert covered2["covered_by"] == [2, 1]

    # 逻辑表保留同样的跨度与覆盖关系
    logical = report["logical_tables"][0]
    assert logical["rows"][1][0]["col_span"] == 2
    assert logical["rows"][1][1]["covered_by"] == [1, 0]
    assert logical["rows"][2][1]["row_span"] == 2
    assert logical["rows"][3][1]["covered_by"] == [2, 1]


@needs_typst
@needs_pdfplumber
def test_cross_page_long_table_merges(tmp_path) -> None:
    project = make_project(tmp_path)
    rows = "".join(f"[R{i:02d}], [项目{i:02d}], [单位{i:02d}], " for i in range(55))
    compile_and_index(
        project,
        "#table(columns: (30mm, 40mm, 30mm), "
        "table.header([编号], [名称], [单位], repeat: true), "
        f"{rows})\n",
    )

    report = extract_tables(project)

    assert report["status"] == "ok"
    summary = report["summary"]
    assert summary["tables"] >= 2
    assert summary["logical_tables"] == 1
    assert summary["merged"] >= 1

    assert len(report["logical_tables"]) == 1
    logical = report["logical_tables"][0]
    assert logical["merged"] is True
    # 字体无关结构断言（S01）：每页可容纳行数随字体度量变化（SimSun 45 行/页、
    # Noto 44 行/页等），不钉死分页边界；只断言分段连续覆盖与内容完整有序。
    assert logical["segment_count"] >= 2
    assert logical["segment_count"] == len(logical["segments"])
    assert summary["tables"] == logical["segment_count"]
    pages = [seg["page"] for seg in logical["segments"]]
    assert pages[0] == 1
    assert pages == sorted(pages) and len(set(pages)) == len(pages)
    assert logical["segments"][0]["row_start"] == 0
    for prev, cur in zip(logical["segments"], logical["segments"][1:]):
        assert cur["row_start"] == prev["row_end"] + 1
    # 逻辑表总行数 = 表头 1 + 数据 55，重复表头被剔除
    assert logical["row_count"] == 56
    assert logical["segments"][-1]["row_end"] == logical["row_count"] - 1
    first_col = [row[0]["text"] for row in logical["rows"]]
    assert first_col[0] == "编号"
    assert first_col.count("编号") == 1
    assert first_col[1:] == [f"R{i:02d}" for i in range(55)]

    repeated = logical["repeated_header_rows"]
    assert len(repeated) == logical["segment_count"] - 1
    for idx, entry in enumerate(repeated, 1):
        assert entry["page"] == logical["segments"][idx]["page"]
        assert entry["rows"] == [0]
        assert entry["physical_rows"] == [0]

    physical = sorted(report["tables"], key=lambda t: t["page"])
    assert all(
        t["logical_table_id"] == logical["logical_table_id"] for t in physical
    )
    assert physical[0]["is_continuation"] is False
    for prev, cur in zip(physical, physical[1:]):
        assert cur["is_continuation"] is True
        assert cur["continuation_of"] == prev["table_id"]


@needs_typst
@needs_pdfplumber
def test_scoring_table_candidates(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_and_index(
        project,
        "#table(columns: (30mm, 20mm, 60mm), "
        "table.header([评分项], [分值], [评分标准]), "
        "[质量], [20], [优良完整得满分], "
        "[进度], [10], [计划合理得满分])\n",
    )

    report = extract_tables(project)

    assert report["summary"]["scoring_candidates"] == 2
    table = report["tables"][0]
    assert table["scoring_table"] is True
    assert report["logical_tables"][0]["scoring_table"] is True

    candidates = report["scoring_candidates"]
    assert len(candidates) == 2
    assert [c["texts"] for c in candidates] == [
        ["质量", "20", "优良完整得满分"],
        ["进度", "10", "计划合理得满分"],
    ]
    for idx, candidate in enumerate(candidates):
        assert candidate["page"] == 1
        assert candidate["locator"]["page"] == 1
        assert candidate["data_index"] == idx
        assert candidate["confidence"] == "structure_only"
        locator_bbox = candidate["locator"]["bbox"]
        assert locator_bbox["x1"] > locator_bbox["x0"]
        assert locator_bbox["bottom"] > locator_bbox["top"]
    assert candidates[0]["locator"]["bbox"]["top"] < candidates[1]["locator"]["bbox"]["top"]

    written = json.loads(
        (project / "analysis" / "tables" / "scoring-candidates.json").read_text(
            encoding="utf-8"
        )
    )
    written_candidates = written["candidates"]
    assert len(written_candidates) == 2
    assert [c["candidate_id"] for c in written_candidates] == [
        c["candidate_id"] for c in candidates
    ]
    assert written["summary"]["scoring_candidates"] == 2


@needs_typst
@needs_pdfplumber
def test_pdf_without_tables(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_and_index(project, "这是没有表格的正文段落，计划工期 420 日历天。\n")

    report = extract_tables(project)

    assert report["status"] == "ok"
    assert report["summary"]["tables"] == 0
    assert report["summary"]["logical_tables"] == 0
    assert report["summary"]["errors"] == 0
    assert report["tables"] == []
    assert report["logical_tables"] == []
    assert (project / "analysis" / "tables" / "index.json").is_file()


def test_backend_missing_is_explicit_error(tmp_path, monkeypatch) -> None:
    project = make_project(tmp_path)
    monkeypatch.setattr(
        tables_module,
        "table_backend_available",
        lambda: (False, "未安装 pdfplumber: simulated missing"),
    )

    with pytest.raises(TableExtractionError) as excinfo:
        extract_tables(project)

    assert excinfo.value.code == "backend_missing"
    assert "pdfplumber" in str(excinfo.value)
    # 不得写出貌似成功的空报告
    assert not (project / "analysis" / "tables" / "index.json").exists()


def test_invalid_strategy_rejected(tmp_path) -> None:
    project = make_project(tmp_path)
    with pytest.raises(TableExtractionError) as excinfo:
        extract_tables(project, strategy="bogus")
    assert excinfo.value.code == "invalid_strategy"


@needs_typst
@needs_pdfplumber
def test_encrypted_pdf_recorded_others_continue(tmp_path) -> None:
    from pypdf import PdfReader, PdfWriter

    project = make_project(tmp_path)
    source_pdf = compile_pdf(project, BASIC_BODY)
    index_inputs(project)

    reader = PdfReader(str(source_pdf))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt("secret123")
    locked = project / "input" / "locked.pdf"
    with locked.open("wb") as fh:
        writer.write(fh)
    index_inputs(project)

    report = extract_tables(project)

    assert report["status"] == "partial"
    assert report["summary"]["errors"] >= 1
    # 其他未加密源继续抽取
    assert report["summary"]["tables"] == 1
    encrypted_errors = [
        e for e in report["errors"] if e["code"] == "encrypted"
    ]
    assert len(encrypted_errors) == 1
    assert encrypted_errors[0]["path"] == "input/locked.pdf"
    detail = next(s for s in report["sources"] if s["path"] == "input/locked.pdf")
    assert detail["status"] == "error"
    assert detail["tables"] == 0


@needs_typst
@needs_pdfplumber
def test_repeat_run_ids_stable(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_and_index(
        project,
        "#table(columns: (30mm, 20mm, 60mm), "
        "table.header([评分项], [分值], [评分标准]), "
        "[质量], [20], [优良完整得满分])\n",
    )

    first = extract_tables(project)
    second = extract_tables(project)

    assert [t["table_id"] for t in first["tables"]] == [
        t["table_id"] for t in second["tables"]
    ]
    assert [t["logical_table_id"] for t in first["logical_tables"]] == [
        t["logical_table_id"] for t in second["logical_tables"]
    ]
    assert [c["candidate_id"] for c in first["scoring_candidates"]] == [
        c["candidate_id"] for c in second["scoring_candidates"]
    ]


@needs_typst
@needs_pdfplumber
def test_text_strategy_borderless_table_low_confidence(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_and_index(
        project,
        "#set table(stroke: none)\n"
        "#table(columns: (30mm, 40mm, 30mm), "
        "[编号], [名称], [单位], "
        "[001], [冷冻水管道], [m], "
        "[002], [阀门], [个])\n",
    )

    report = extract_tables(project, strategy="text")

    assert report["summary"]["tables"] == 1
    table = report["tables"][0]
    assert table["header_text"] == ["编号", "名称", "单位"]
    assert table["row_count"] >= 2
    assert "冷冻水管道" in all_texts(table)
    assert table["structure_confidence"] == "low"
    assert table["needs_review"] is True
    assert report["logical_tables"][0]["structure_confidence"] == "low"
    assert report["logical_tables"][0]["needs_review"] is True


@needs_typst
@needs_pdfplumber
def test_cli_ingest_tables_json_and_text(tmp_path, capsys) -> None:
    project = make_project(tmp_path)
    compile_pdf(project, BASIC_BODY)

    rc = main(["ingest", "--project", str(project), "--tables", "--json"])
    out = capsys.readouterr().out
    assert rc == 0
    data = json.loads(out)
    assert data["tables"]["tables"] == 1
    assert data["tables"]["logical_tables"] == 1
    assert data["tables"]["merged"] == 0
    assert data["tables"]["scoring_candidates"] == 0
    assert (project / "analysis" / "tables" / "index.json").is_file()
    assert (project / "analysis" / "tables" / "scoring-candidates.json").is_file()

    rc = main(["ingest", "--project", str(project), "--tables"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "表格 1 个" in out
    assert "逻辑表 1 个" in out
    assert "跨页合并 0 个" in out
    assert "评分候选 0 个" in out
    assert "analysis/tables/index.json" in out
    assert "analysis/tables/scoring-candidates.json" in out


def test_cli_ingest_without_tables_unchanged(tmp_path, capsys) -> None:
    project = make_project(tmp_path)
    (project / "input" / "notes.txt").write_text("补充说明：工期 420 日历天。", encoding="utf-8")

    rc = main(["ingest", "--project", str(project), "--json"])
    out = capsys.readouterr().out

    assert rc == 0
    data = json.loads(out)
    assert "tables" not in data
    assert not (project / "analysis" / "tables" / "index.json").exists()


def test_cli_backend_missing_returns_1(tmp_path, capsys, monkeypatch) -> None:
    project = make_project(tmp_path)
    (project / "input" / "notes.txt").write_text("补充说明。", encoding="utf-8")
    monkeypatch.setattr(
        tables_module,
        "table_backend_available",
        lambda: (False, "未安装 pdfplumber: simulated missing"),
    )

    rc = main(["ingest", "--project", str(project), "--tables", "--json"])
    out = capsys.readouterr().out

    assert rc == 1
    payload = json.loads(out)
    assert payload["ok"] is False
    assert payload["code"] == "backend_missing"


def test_doctor_lists_pdfplumber_optional() -> None:
    # 用途登记与 doctor 检查项都必须存在，且为可选（未装不拖垮核心检查）
    assert OPTIONAL_MODULES["pdfplumber"] == "PDF 表格结构抽取（extra: tables）"
    report = run_doctor()
    checks = {c["name"]: c for c in report["checks"]}
    assert "optional:pdfplumber" in checks
    item = checks["optional:pdfplumber"]
    assert item["required"] is False
    assert item["status"] in ("ok", "warn")


# ---- T20 多行表头 ----

AUTO_TWO_ROW_BODY = (
    "#table(columns: (25mm, 35mm, 35mm, 25mm), "
    "table.cell(rowspan: 2)[编号], table.cell(colspan: 2)[基本信息], "
    "table.cell(rowspan: 2)[单位], "
    "[名称], [代码], "
    "[001], [冷冻水管道], [PIPE-01], [m], "
    "[002], [阀门], [VALVE-02], [个])\n"
)


@needs_typst
@needs_pdfplumber
def test_two_row_header_auto_detected(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_and_index(project, AUTO_TWO_ROW_BODY)

    report = extract_tables(project)

    assert report["status"] == "ok"
    assert report["summary"]["tables"] == 1
    table = report["tables"][0]
    # 首行存在 colspan、第二行非空、首两行无纯数字 -> 自动两行表头
    assert table["header_detection"] == "auto_two_row"
    assert table["header_rows"] == [0, 1]
    assert table["header_row_count"] == 2
    # 按列拼接，合并单元格文本不重复
    assert table["header_text"] == ["编号", "基本信息/名称", "代码", "单位"]
    assert table["header_row_texts"][0] == ["编号", "基本信息", "", "单位"]
    assert table["header_row_texts"][1] == ["", "名称", "代码", ""]
    assert table["scoring_table"] is False
    # 数据行不受表头识别影响
    assert row_texts(table)[2:] == [
        ["001", "冷冻水管道", "PIPE-01", "m"],
        ["002", "阀门", "VALVE-02", "个"],
    ]
    logical = report["logical_tables"][0]
    assert logical["header_detection"] == "auto_two_row"
    assert logical["header_rows"] == [0, 1]
    assert logical["header_text"] == table["header_text"]
    assert logical["header_row_texts"] == table["header_row_texts"]


@needs_typst
@needs_pdfplumber
def test_single_row_header_default_detection(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_and_index(project, BASIC_BODY)

    report = extract_tables(project)

    table = report["tables"][0]
    assert table["header_detection"] == "default_first_row"
    assert table["header_rows"] == [0]
    assert table["header_row_count"] == 1
    assert table["header_text"] == ["编号", "名称", "单位"]
    assert table["header_row_texts"] == [["编号", "名称", "单位"]]


@needs_typst
@needs_pdfplumber
def test_two_row_header_auto_not_triggered_by_pure_numbers(tmp_path) -> None:
    # 首行无 colspan -> 不自动识别两行，即使第二行非文本数字之外
    project = make_project(tmp_path)
    compile_and_index(
        project,
        "#table(columns: (30mm, 40mm, 30mm), "
        "[编号], [名称], [单位], "
        "[代号], [品名], [计量单位], "
        "[001], [冷冻水管道], [m])\n",
    )

    report = extract_tables(project)

    table = report["tables"][0]
    assert table["header_detection"] == "default_first_row"
    assert table["header_rows"] == [0]
    assert table["header_text"] == ["编号", "名称", "单位"]


@needs_typst
@needs_pdfplumber
def test_explicit_two_row_header(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_and_index(
        project,
        "#table(columns: (30mm, 40mm, 30mm), "
        "[编号], [名称], [单位], "
        "[代号], [品名], [计量单位], "
        "[001], [冷冻水管道], [m], "
        "[002], [阀门], [个])\n",
    )

    default_report = extract_tables(project)
    assert default_report["tables"][0]["header_detection"] == "default_first_row"

    report = extract_tables(project, header_rows=2)

    assert report["header_rows_requested"] == 2
    table = report["tables"][0]
    assert table["header_detection"] == "explicit"
    assert table["header_rows"] == [0, 1]
    assert table["header_text"] == ["编号/代号", "名称/品名", "单位/计量单位"]
    assert row_texts(table)[2:] == [
        ["001", "冷冻水管道", "m"],
        ["002", "阀门", "个"],
    ]


@needs_typst
@needs_pdfplumber
def test_explicit_three_row_header(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_and_index(
        project,
        "#table(columns: (30mm, 40mm, 30mm), "
        "[编号], [名称], [单位], "
        "[代号], [品名], [符号], "
        "[子号], [别称], [说明], "
        "[001], [冷冻水管道], [m])\n",
    )

    report = extract_tables(project, header_rows=3)

    table = report["tables"][0]
    assert table["header_detection"] == "explicit"
    assert table["header_rows"] == [0, 1, 2]
    assert table["header_row_count"] == 3
    assert table["header_text"] == [
        "编号/代号/子号",
        "名称/品名/别称",
        "单位/符号/说明",
    ]
    assert row_texts(table)[3:] == [["001", "冷冻水管道", "m"]]


@needs_typst
@needs_pdfplumber
def test_explicit_header_rows_exceeding_row_count_rejected(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_and_index(
        project,
        "#table(columns: (30mm, 40mm, 30mm), "
        "[编号], [名称], [单位], "
        "[001], [冷冻水管道], [m])\n",
    )

    with pytest.raises(TableExtractionError) as excinfo:
        extract_tables(project, header_rows=3)

    assert excinfo.value.code == "invalid_header_rows"


def test_invalid_header_rows_param_values(tmp_path) -> None:
    project = make_project(tmp_path)

    for bad in (0, 4, -1, 2.0, "2", True):
        with pytest.raises(TableExtractionError) as excinfo:
            extract_tables(project, header_rows=bad)
        assert excinfo.value.code == "invalid_header_rows"


@needs_typst
@needs_pdfplumber
def test_scoring_two_row_header_candidates_skip_both_rows(tmp_path) -> None:
    project = make_project(tmp_path)
    compile_and_index(
        project,
        "#table(columns: (20mm, 30mm, 40mm, 20mm), "
        "table.cell(rowspan: 2)[序号], table.cell(colspan: 2)[评分], "
        "table.cell(rowspan: 2)[分值], "
        "[名称], [标准], "
        "[1], [质量], [优良完整得满分], [20], "
        "[2], [进度], [计划合理得满分], [10])\n",
    )

    report = extract_tables(project)

    table = report["tables"][0]
    assert table["header_detection"] == "auto_two_row"
    assert table["header_text"] == ["序号", "评分/名称", "标准", "分值"]
    assert table["scoring_table"] is True
    assert report["summary"]["scoring_candidates"] == 2
    candidates = report["scoring_candidates"]
    assert [c["texts"] for c in candidates] == [
        ["1", "质量", "优良完整得满分", "20"],
        ["2", "进度", "计划合理得满分", "10"],
    ]
    assert [c["data_index"] for c in candidates] == [0, 1]
    for candidate in candidates:
        assert candidate["header_text"] == table["header_text"]
        assert candidate["header_rows"] == [0, 1]
        assert candidate["header_detection"] == "auto_two_row"
        assert candidate["column_count"] == 4


@needs_typst
@needs_pdfplumber
def test_cross_page_two_row_header_merges(tmp_path) -> None:
    project = make_project(tmp_path)
    rows = "".join(f"[R{i:02d}], [项目{i:02d}], [单位{i:02d}], " for i in range(55))
    compile_and_index(
        project,
        "#table(columns: (30mm, 40mm, 30mm), "
        "table.header("
        "table.cell(rowspan: 2)[编号], table.cell(colspan: 2)[基本信息], "
        "[名称], [单位], "
        "repeat: true), "
        f"{rows})\n",
    )

    report = extract_tables(project)

    assert report["status"] == "ok"
    logical_tables = report["logical_tables"]
    assert len(logical_tables) == 1
    logical = logical_tables[0]
    assert logical["merged"] is True
    # 同上：字体无关结构断言，不钉死分页边界（S01）。
    assert logical["segment_count"] >= 2
    assert logical["segment_count"] == len(logical["segments"])
    seg_pages = [seg["page"] for seg in logical["segments"]]
    assert seg_pages[0] == 1
    assert seg_pages == sorted(seg_pages) and len(set(seg_pages)) == len(seg_pages)
    assert logical["segments"][0]["row_start"] == 0
    for prev, cur in zip(logical["segments"], logical["segments"][1:]):
        assert cur["row_start"] == prev["row_end"] + 1
    assert logical["header_detection"] == "auto_two_row"
    assert logical["header_rows"] == [0, 1]
    assert logical["header_text"] == ["编号", "基本信息/名称", "单位"]
    # 逻辑表 = 两行表头 + 55 数据行，续页重复表头被剔除
    assert logical["row_count"] == 57
    assert logical["segments"][-1]["row_end"] == logical["row_count"] - 1
    assert logical["rows"][2][0]["text"] == "R00"
    first_col = [row[0]["text"] for row in logical["rows"][:2]]
    assert first_col == ["编号", ""]
    assert logical["rows"][-1][0]["text"] == "R54"
    second_col_header = [logical["rows"][0][1]["text"], logical["rows"][1][1]["text"]]
    assert second_col_header == ["基本信息", "名称"]

    repeated = logical["repeated_header_rows"]
    assert len(repeated) == logical["segment_count"] - 1
    for idx, entry in enumerate(repeated, 1):
        assert entry["page"] == logical["segments"][idx]["page"]
        assert entry["rows"] == [0, 1]
        assert entry["physical_rows"] == [0, 1]


def test_cli_table_header_rows_without_tables_rejected(tmp_path, capsys) -> None:
    project = make_project(tmp_path)

    rc = main([
        "ingest", "--project", str(project),
        "--table-header-rows", "2", "--json",
    ])
    out = capsys.readouterr().out

    assert rc == 1
    payload = json.loads(out)
    assert payload["ok"] is False
    assert payload["code"] == "header_rows_without_tables"
    assert not (project / "analysis" / "index.json").exists()


@needs_typst
@needs_pdfplumber
def test_cli_table_header_rows_with_tables(tmp_path, capsys) -> None:
    project = make_project(tmp_path)
    compile_pdf(project, AUTO_TWO_ROW_BODY)

    rc = main([
        "ingest", "--project", str(project),
        "--tables", "--table-header-rows", "2", "--json",
    ])
    out = capsys.readouterr().out

    assert rc == 0
    data = json.loads(out)
    assert data["tables"]["tables"] == 1
    written = json.loads(
        (project / "analysis" / "tables" / "index.json").read_text(encoding="utf-8")
    )
    assert written["header_rows_requested"] == 2
    table = written["tables"][0]
    assert table["header_detection"] == "explicit"
    assert table["header_rows"] == [0, 1]
    assert table["header_text"] == ["编号", "基本信息/名称", "代码", "单位"]


def test_cli_table_header_rows_invalid_range_returns_1(tmp_path, capsys) -> None:
    project = make_project(tmp_path)
    (project / "input" / "notes.txt").write_text("补充说明。", encoding="utf-8")

    rc = main([
        "ingest", "--project", str(project),
        "--tables", "--table-header-rows", "9", "--json",
    ])
    out = capsys.readouterr().out

    assert rc == 1
    payload = json.loads(out)
    assert payload["ok"] is False
    assert payload["code"] == "invalid_header_rows"
