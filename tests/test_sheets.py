"""XLSX 工作表结构抽取测试：多表/类型/公式与缓存值/合并单元格/表头候选、
损坏源、后端缺失、过滤器、截断上限、确定性与零表报告。
样本全部用 openpyxl 现场生成（合成数据，不含真实投标资料）。"""

from __future__ import annotations

import datetime
import importlib.util
import json
import re
import zipfile
from pathlib import Path

import pytest

from tenderblueprint.ingest import sheets as sheets_module
from tenderblueprint.ingest.indexer import index_inputs
from tenderblueprint.ingest.sheets import SheetExtractionError, extract_sheets
from tenderblueprint.workflow.state import init_project

needs_openpyxl = pytest.mark.skipif(
    importlib.util.find_spec("openpyxl") is None,
    reason="需要 openpyxl（extra: ingest）",
)


def make_project(tmp_path: Path) -> Path:
    init_project(tmp_path, name="XLSX 工作表测试")
    return tmp_path


def cells_by_coord(sheet: dict) -> dict[str, dict]:
    return {rec["coordinate"]: rec for rec in sheet["rows"]}


def make_basic_workbook(path: Path) -> Path:
    """两张合成表：字符串/数字/布尔/日期/公式/合并/空单元格/错误值/数字格式。"""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "清单"
    ws["A1"] = "编码"
    ws["B1"] = "名称"
    ws["C1"] = "数量"
    ws["D1"] = "单位"
    ws["A2"] = "001"  # 看似数字的文本编码，必须保留为字符串而非数值 1
    ws["B2"] = "冷冻水管道"
    ws["C2"] = 100
    ws["D2"] = "m"
    ws["A3"] = "002"
    ws["B3"] = "阀门"
    ws["C3"] = 5.5
    ws["C3"].number_format = "0.00"
    ws["D3"] = "个"
    ws["A4"] = "合计"
    ws["C4"] = "=SUM(C2:C3)"
    ws["B5"] = datetime.date(2026, 12, 10)
    ws["B6"] = datetime.datetime(2026, 12, 10, 9, 30, 0)
    ws["B7"] = True
    err = ws["C6"]
    err.value = "#DIV/0!"
    err.data_type = "e"
    ws["A8"] = "合并项"
    ws.merge_cells("A8:B8")
    ws["A9"] = "分项"
    ws["B9"] = "说明"

    ws2 = wb.create_sheet("评分表")
    ws2["A1"] = "评分项"
    ws2["B1"] = "分值"
    ws2["A2"] = "质量"
    ws2["B2"] = 20

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))
    wb.close()
    return path


def patch_formula_cache_value(xlsx_path: Path, cached: str = "105.5") -> None:
    """给公式单元格补写缓存值 <v>，模拟 Excel 保存后带缓存的真实文件。

    openpyxl 写出的公式格只有 <f> 没有 <v>；Excel/WPS 保存时会带缓存值。
    本 helper 只改合成文件的 sheet1.xml 公式格，插入 <v>缓存值</v>。
    """
    zin = zipfile.ZipFile(str(xlsx_path))
    items = {name: zin.read(name) for name in zin.namelist()}
    zin.close()
    patched = False
    for name, data in items.items():
        if re.match(r"xl/worksheets/sheet\d+\.xml$", name):
            text = data.decode("utf-8")
            new_text, count = re.subn(
                r"(<f>[^<]*</f>)(<v>[^<]*</v>)?",
                rf"\1<v>{cached}</v>",
                text,
                count=1,
            )
            if count:
                items[name] = new_text.encode("utf-8")
                patched = True
    assert patched, "未找到可注入缓存值的公式单元格"
    with zipfile.ZipFile(str(xlsx_path), "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in items.items():
            zout.writestr(name, data)


def make_zero_sheet_workbook(path: Path) -> Path:
    """手工构造零工作表 xlsx：openpyxl 不允许保存零表工作簿，
    故对单表文件打补丁，清空 workbook.xml 的 <sheets> 内容。"""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "唯一表"
    ws["A1"] = "x"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))
    wb.close()

    zin = zipfile.ZipFile(str(path))
    items = {name: zin.read(name) for name in zin.namelist()}
    zin.close()
    text = items["xl/workbook.xml"].decode("utf-8")
    items["xl/workbook.xml"] = re.sub(
        r"<sheets>.*?</sheets>", "<sheets></sheets>", text, flags=re.S
    ).encode("utf-8")
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in items.items():
            zout.writestr(name, data)
    return path


def index_and_extract(project: Path, **kwargs):
    index_inputs(project)
    return extract_sheets(project, **kwargs)


def source_detail(project: Path, report: dict, path_name: str) -> dict:
    entry = next(s for s in report["sources"] if s["path"] == path_name)
    detail_path = project / "analysis" / "sheets" / f"{entry['source_id']}.json"
    return json.loads(detail_path.read_text(encoding="utf-8"))


@needs_openpyxl
def test_multi_sheet_types_and_values(tmp_path) -> None:
    project = make_project(tmp_path)
    make_basic_workbook(project / "input" / "boq.xlsx")

    report = index_and_extract(project)

    assert report["status"] == "ok"
    assert report["errors"] == []
    assert report["summary"]["sources"] == 1
    assert report["summary"]["sheets"] == 2
    assert report["summary"]["errors"] == 0

    detail = source_detail(project, report, "input/boq.xlsx")
    assert [s["name"] for s in detail["sheets"]] == ["清单", "评分表"]

    ws = detail["sheets"][0]
    assert ws["max_row"] == 9
    assert ws["dimensions"] == "A1:D9"
    cells = cells_by_coord(ws)

    # 字符串编码保留文本，不转数值
    assert cells["A2"]["value"] == "001"
    assert cells["A2"]["data_type"] == "s"
    # 整数与浮点
    assert cells["C2"]["value"] == 100
    assert cells["C3"]["value"] == 5.5
    assert cells["C3"]["number_format"] == "0.00"
    # 布尔
    assert cells["B7"]["value"] is True
    assert cells["B7"]["data_type"] == "b"
    # 日期/时间转 ISO 字符串
    assert cells["B5"]["value"].startswith("2026-12-10")
    assert cells["B5"]["data_type"] == "d"
    assert cells["B6"]["value"].startswith("2026-12-10T09:30:00")
    # 错误值保留文本并标 error
    assert cells["C6"]["value"] == "#DIV/0!"
    assert cells["C6"]["data_type"] == "error"
    # 普通格无公式：formula 为 null，cached_value_null 为 false
    assert cells["A1"]["formula"] is None
    assert cells["A1"]["cached_value_null"] is False
    assert cells["A1"]["covered_by"] is None
    # 空单元格省略：从未写入的坐标不出现
    assert "D9" not in cells
    assert "E1" not in cells
    assert all(rec["value"] is not None or rec["formula"] is not None or rec["covered_by"] for rec in ws["rows"])

    # 第二张表坐标独立正确
    ws2 = detail["sheets"][1]
    cells2 = cells_by_coord(ws2)
    assert cells2["A1"]["value"] == "评分项"
    assert cells2["B2"]["value"] == 20

    index_written = json.loads(
        (project / "analysis" / "sheets" / "index.json").read_text(encoding="utf-8")
    )
    assert index_written["summary"] == report["summary"]
    # index.json 只含摘要，不含逐格 rows
    slim_sheet = index_written["sources"][0]["sheets"][0]
    assert "rows" not in slim_sheet
    assert slim_sheet["name"] == "清单"


@needs_openpyxl
def test_formula_without_cached_value_is_null_not_zero(tmp_path) -> None:
    project = make_project(tmp_path)
    make_basic_workbook(project / "input" / "boq.xlsx")

    report = index_and_extract(project)
    detail = source_detail(project, report, "input/boq.xlsx")
    cells = cells_by_coord(detail["sheets"][0])

    rec = cells["C4"]
    assert rec["formula"] == "=SUM(C2:C3)"
    # openpyxl 写出的文件没有缓存值：value 必须为 null，禁止记 0
    assert rec["value"] is None
    assert rec["cached_value_null"] is True
    assert rec["data_type"] == "f"
    assert report["summary"]["formulas"] == 1


@needs_openpyxl
def test_formula_with_cached_value_keeps_both(tmp_path) -> None:
    project = make_project(tmp_path)
    path = make_basic_workbook(project / "input" / "boq.xlsx")
    patch_formula_cache_value(path, cached="105.5")

    report = index_and_extract(project)
    detail = source_detail(project, report, "input/boq.xlsx")
    cells = cells_by_coord(detail["sheets"][0])

    rec = cells["C4"]
    assert rec["formula"] == "=SUM(C2:C3)"
    assert rec["value"] == 105.5
    assert rec["cached_value_null"] is False


@needs_openpyxl
def test_merged_cells_anchor_and_covered(tmp_path) -> None:
    project = make_project(tmp_path)
    make_basic_workbook(project / "input" / "boq.xlsx")

    report = index_and_extract(project)
    assert report["summary"]["merged_ranges"] == 1

    detail = source_detail(project, report, "input/boq.xlsx")
    ws = detail["sheets"][0]
    assert ws["merged_ranges"] == [
        {
            "range": "A8:B8",
            "min_row": 8,
            "max_row": 8,
            "min_col": 1,
            "max_col": 2,
            "anchor": "A8",
        }
    ]

    cells = cells_by_coord(ws)
    assert cells["A8"]["value"] == "合并项"
    assert cells["A8"]["covered_by"] is None
    # 被覆盖格指向锚点且值为空，不重复内容
    assert cells["B8"]["covered_by"] == "A8"
    assert cells["B8"]["value"] is None
    values = [rec["value"] for rec in ws["rows"] if rec["value"] is not None]
    assert values.count("合并项") == 1


@needs_openpyxl
def test_header_candidates_first_nonempty_rows(tmp_path) -> None:
    project = make_project(tmp_path)
    make_basic_workbook(project / "input" / "boq.xlsx")

    report = index_and_extract(project)
    detail = source_detail(project, report, "input/boq.xlsx")
    ws = detail["sheets"][0]

    candidates = ws["header_candidates"]
    # 仅候选：前 5 个非空行，行号与按列对齐文本
    assert candidates[0] == {"row": 1, "texts": ["编码", "名称", "数量", "单位"]}
    assert candidates[1]["row"] == 2
    assert candidates[1]["texts"][:4] == ["001", "冷冻水管道", "100", "m"]
    assert len(candidates) <= 5
    rows = [c["row"] for c in candidates]
    assert rows == sorted(rows)
    # 本表前 9 行均非空，候选只取前 5 行（行 8 合并项不在候选内）
    assert rows == [1, 2, 3, 4, 5]


@needs_openpyxl
def test_corrupt_xlsx_recorded_others_continue(tmp_path) -> None:
    project = make_project(tmp_path)
    make_basic_workbook(project / "input" / "good.xlsx")
    bad = project / "input" / "bad.xlsx"
    make_basic_workbook(bad)
    index_inputs(project)
    # 索引完成后把文件换成损坏内容，触发加载期 unparseable
    bad.write_bytes(b"this is not a zip file")

    report = extract_sheets(project)

    assert report["status"] == "partial"
    assert report["summary"]["errors"] == 1
    err = report["errors"][0]
    assert err["code"] == "unparseable"
    assert err["path"] == "input/bad.xlsx"
    # 其他源继续抽取
    good = next(s for s in report["sources"] if s["path"] == "input/good.xlsx")
    assert good["status"] == "ok"
    assert len(good["sheets"]) == 2


@needs_openpyxl
def test_backend_missing_is_explicit_error(tmp_path, monkeypatch) -> None:
    project = make_project(tmp_path)
    make_basic_workbook(project / "input" / "boq.xlsx")
    index_inputs(project)
    monkeypatch.setattr(
        sheets_module,
        "sheet_backend_available",
        lambda: (False, "未安装 openpyxl: simulated missing"),
    )

    with pytest.raises(SheetExtractionError) as excinfo:
        extract_sheets(project)

    assert excinfo.value.code == "backend_missing"
    assert "uv sync --extra ingest" in str(excinfo.value)
    assert not (project / "analysis" / "sheets" / "index.json").exists()


def test_index_missing_raises(tmp_path) -> None:
    project = make_project(tmp_path)
    with pytest.raises(SheetExtractionError) as excinfo:
        extract_sheets(project)
    assert excinfo.value.code == "index_missing"


@needs_openpyxl
def test_unknown_source_filter_rejected(tmp_path) -> None:
    project = make_project(tmp_path)
    make_basic_workbook(project / "input" / "boq.xlsx")
    index_inputs(project)

    with pytest.raises(SheetExtractionError) as excinfo:
        extract_sheets(project, sources=["src-doesnotexist"])

    assert excinfo.value.code == "unknown_source"
    assert "src-doesnotexist" in str(excinfo.value.details["unknown"])


@needs_openpyxl
def test_source_filter_by_path_limits_scope(tmp_path) -> None:
    project = make_project(tmp_path)
    make_basic_workbook(project / "input" / "a.xlsx")
    make_basic_workbook(project / "input" / "b.xlsx")
    index_inputs(project)

    report = extract_sheets(project, sources=["input/a.xlsx"])

    assert report["summary"]["sources"] == 1
    assert report["sources"][0]["path"] == "input/a.xlsx"


@needs_openpyxl
def test_cell_limit_truncation_is_visible(tmp_path, monkeypatch) -> None:
    # 用小上限验证截断机制本身（真实上限 200000 见模块常量断言）；
    # 生成两万格只为验证机制，不必真写 200001 格拖慢测试。
    assert sheets_module.CELL_LIMIT == 200000
    monkeypatch.setattr(sheets_module, "CELL_LIMIT", 5)

    project = make_project(tmp_path)
    make_basic_workbook(project / "input" / "boq.xlsx")

    report = index_and_extract(project)
    detail = source_detail(project, report, "input/boq.xlsx")
    ws = detail["sheets"][0]

    assert ws["truncated"] is True
    assert ws["truncated_at"] is not None
    assert len(ws["rows"]) == 5
    assert report["summary"]["truncated"] == 1
    # 未截断的第二张表无截断标记
    assert detail["sheets"][1]["truncated"] is False
    assert detail["sheets"][1]["truncated_at"] is None


@needs_openpyxl
def test_repeat_run_deterministic_and_stale_cleaned(tmp_path) -> None:
    project = make_project(tmp_path)
    make_basic_workbook(project / "input" / "boq.xlsx")
    index_inputs(project)
    extract_sheets(project)

    first_bytes = {
        p.name: p.read_bytes() for p in (project / "analysis" / "sheets").glob("*")
    }
    # 植入陈旧文件，重复运行应清理
    stale = project / "analysis" / "sheets" / "stale.json"
    stale.write_text('{"stale": true}', encoding="utf-8")

    second = extract_sheets(project)

    assert not stale.exists()
    first_stripped = {
        k: v
        for k, v in json.loads(first_bytes["index.json"]).items()
        if k != "generated_at"
    }
    second_stripped = {k: v for k, v in second.items() if k != "generated_at"}
    assert first_stripped == second_stripped
    # 每源明细文件字节一致
    for name, data in first_bytes.items():
        if name == "index.json":
            continue
        assert (project / "analysis" / "sheets" / name).read_bytes() == data


@needs_openpyxl
def test_write_report_false_creates_no_files(tmp_path) -> None:
    project = make_project(tmp_path)
    make_basic_workbook(project / "input" / "boq.xlsx")
    index_inputs(project)

    report = extract_sheets(project, write_report=False)

    assert report["summary"]["sheets"] == 2
    assert not (project / "analysis" / "sheets").exists()


@needs_openpyxl
def test_empty_workbook_zero_sheets_report(tmp_path) -> None:
    project = make_project(tmp_path)
    make_zero_sheet_workbook(project / "input" / "empty.xlsx")

    report = index_and_extract(project)

    assert report["status"] == "ok"
    assert report["summary"]["sources"] == 1
    assert report["summary"]["sheets"] == 0
    assert report["summary"]["cells"] == 0
    entry = report["sources"][0]
    assert entry["path"] == "input/empty.xlsx"
    assert entry["status"] == "ok"
    assert entry["sheets"] == []
    detail = source_detail(project, report, "input/empty.xlsx")
    assert detail["sheets"] == []


@needs_openpyxl
def test_no_xlsx_sources_zero_report(tmp_path) -> None:
    project = make_project(tmp_path)
    (project / "input" / "notes.txt").write_text("补充说明。", encoding="utf-8")

    report = index_and_extract(project)

    assert report["status"] == "ok"
    assert report["summary"]["sources"] == 0
    assert report["summary"]["sheets"] == 0
    assert report["summary"]["cells"] == 0
    assert (project / "analysis" / "sheets" / "index.json").is_file()
