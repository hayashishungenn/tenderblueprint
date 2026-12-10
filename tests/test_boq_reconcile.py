"""BoQ 跨单位换算对账测试（合成数据）。

覆盖：同量纲换算汇总（Decimal）、量纲冲突、缺因子、未知单位、
多区域拆分、完全重复、同区数量冲突、数量无效、文件缺失/坏 JSON、
报告写入与旧文件清理、重复运行一致性。
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from tenderblueprint.engineering.boq_reconcile import (
    BoQReconcileError,
    reconcile_boq,
)
from tenderblueprint.requirements.units import default_units
from tenderblueprint.workflow.state import init_project


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def make_item(
    item_id: str,
    code: str,
    quantity: object,
    unit: str,
    area: str | None = None,
    description: str = "管道安装",
) -> dict:
    item: dict = {
        "item_id": item_id,
        "code": code,
        "description": description,
        "unit": unit,
    }
    if quantity is not _MISSING:
        item["quantity"] = quantity
    if area is not None:
        item["area"] = area
    return item


class _Missing:
    pass


_MISSING = _Missing()


def make_project(tmp_path: Path, items: list[dict], units: list[dict] | None = None) -> Path:
    init_project(tmp_path, name="BoQ 对账测试")
    write_json(tmp_path / "data" / "boq_items.json", items)
    write_json(
        tmp_path / "data" / "units.json",
        units if units is not None else default_units(),
    )
    return tmp_path


def issues_by_code(report: dict, code: str) -> list[dict]:
    return [i for i in report["issues"] if i["code"] == code]


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_mm_and_m_same_code_different_zones_total_2m(tmp_path: Path) -> None:
    project = make_project(
        tmp_path,
        [
            make_item("b1", "PIPE-1", 1000, "mm", area="1F"),
            make_item("b2", "PIPE-1", 1, "m", area="2F"),
        ],
    )
    boq_before = (project / "data" / "boq_items.json").read_bytes()
    units_before = (project / "data" / "units.json").read_bytes()

    report = reconcile_boq(project)

    assert set(report["summary"]) == {
        "items",
        "groups",
        "converted_groups",
        "dimension_conflicts",
        "missing_factors",
        "unknown_units",
        "duplicate_exact",
        "multi_zone_splits",
        "quantity_conflicts",
        "errors",
        "warnings",
    }
    assert report["summary"]["items"] == 2
    assert report["summary"]["groups"] == 1
    assert report["summary"]["converted_groups"] == 1
    assert report["summary"]["errors"] == 0
    assert report["summary"]["warnings"] == 0
    assert report["summary"]["multi_zone_splits"] == 1

    group = report["groups"][0]
    assert group["code"] == "PIPE-1"
    assert group["dimension"] == "length"
    assert group["status"] == "converted"
    assert group["total_in_base"] == 2
    assert Decimal(str(group["total_in_base"])) == Decimal("2")

    conversions = {c["item_id"]: c for c in group["conversions"]}
    assert conversions["b1"]["original_unit"] == "mm"
    assert conversions["b1"]["original_quantity"] == 1000
    assert Decimal(str(conversions["b1"]["factor"])) == Decimal("0.001")
    assert conversions["b1"]["base_unit"] == "m"
    assert Decimal(str(conversions["b1"]["converted_quantity"])) == Decimal("1")
    assert conversions["b2"]["original_quantity"] == 1
    assert Decimal(str(conversions["b2"]["factor"])) == Decimal("1")
    assert Decimal(str(conversions["b2"]["converted_quantity"])) == Decimal("1")

    multi = issues_by_code(report, "multi_zone_split")
    assert len(multi) == 1
    assert multi[0]["severity"] == "info"
    assert multi[0]["item_ids"] == ["b1", "b2"]
    assert multi[0]["zones"] == ["1F", "2F"]

    # 输入只读；报告文件与返回值一致，来源哈希正确。
    assert (project / "data" / "boq_items.json").read_bytes() == boq_before
    assert (project / "data" / "units.json").read_bytes() == units_before
    report_path = project / "analysis" / "boq-reconciliation.json"
    assert read_json(report_path) == report
    assert report["sources"]["boq_items.json"] == sha256_of(
        project / "data" / "boq_items.json"
    )
    assert report["sources"]["units.json"] == sha256_of(project / "data" / "units.json")


def test_decimal_arithmetic_has_no_float_error(tmp_path: Path) -> None:
    # 0.1 m + 100 “毫米”(alias)；浮点直接相加常见 0.30000000000000004 类误差，
    # Decimal 路径应得到精确的 0.2。
    project = make_project(
        tmp_path,
        [
            make_item("b1", "CABLE-2", 0.1, "米", area="1F"),
            make_item("b2", "CABLE-2", 100, "毫米", area="2F"),
        ],
    )
    report = reconcile_boq(project)
    group = report["groups"][0]
    assert Decimal(str(group["total_in_base"])) == Decimal("0.2")
    assert group["total_in_base"] == 0.2
    conversions = {c["item_id"]: c for c in group["conversions"]}
    assert Decimal(str(conversions["b1"]["converted_quantity"])) == Decimal("0.1")
    assert Decimal(str(conversions["b2"]["converted_quantity"])) == Decimal("0.1")


def test_kg_and_m_mixed_is_dimension_conflict_without_sum(tmp_path: Path) -> None:
    project = make_project(
        tmp_path,
        [
            make_item("b1", "MIXED-1", 10, "kg", area="1F", description="设备"),
            make_item("b2", "MIXED-1", 2, "m", area="1F", description="设备"),
        ],
    )
    report = reconcile_boq(project)
    group = report["groups"][0]
    assert group["status"] == "dimension_conflict"
    assert group["total_in_base"] is None
    assert group["reason"]
    assert group["conversions"] == []
    assert report["summary"]["dimension_conflicts"] == 1
    assert report["summary"]["converted_groups"] == 0
    assert report["summary"]["errors"] == 1
    conflict = issues_by_code(report, "dimension_conflict")
    assert len(conflict) == 1
    assert conflict[0]["severity"] == "error"
    assert conflict[0]["item_ids"] == ["b1", "b2"]


def test_custom_unit_without_factor_is_missing_factor(tmp_path: Path) -> None:
    units = default_units() + [
        {
            "unit_id": "u-custom-len",
            "symbol": "自定义长度单位",
            "dimension": "length",
            "base_unit": "m",
        }
    ]
    project = make_project(
        tmp_path,
        [make_item("b1", "CUSTOM-1", 5, "自定义长度单位", area="1F")],
        units=units,
    )
    report = reconcile_boq(project)
    assert report["summary"]["missing_factors"] == 1
    assert report["groups"][0]["total_in_base"] is None
    assert report["groups"][0]["status"] == "blocked"
    issue = issues_by_code(report, "missing_factor")[0]
    assert issue["severity"] == "error"
    assert issue["item_ids"] == ["b1"]


def test_non_positive_factor_is_missing_factor(tmp_path: Path) -> None:
    units = default_units() + [
        {
            "unit_id": "u-custom-zero",
            "symbol": "零因子单位",
            "dimension": "length",
            "base_unit": "m",
            "factor_to_base": 0,
        }
    ]
    project = make_project(
        tmp_path,
        [make_item("b1", "CUSTOM-2", 5, "零因子单位", area="1F")],
        units=units,
    )
    report = reconcile_boq(project)
    assert report["summary"]["missing_factors"] == 1
    assert report["groups"][0]["total_in_base"] is None


def test_unknown_unit(tmp_path: Path) -> None:
    project = make_project(
        tmp_path,
        [make_item("b1", "UNKNOWN-1", 3, "不存在的单位", area="1F")],
    )
    report = reconcile_boq(project)
    assert report["summary"]["unknown_units"] == 1
    assert report["groups"][0]["total_in_base"] is None
    assert report["groups"][0]["status"] == "blocked"
    issue = issues_by_code(report, "unknown_unit")[0]
    assert issue["severity"] == "error"
    assert issue["item_ids"] == ["b1"]
    assert issue["zone"] == "1F"


def test_multi_zone_split_with_different_quantities_is_allowed(tmp_path: Path) -> None:
    project = make_project(
        tmp_path,
        [
            make_item("b1", "ZONE-1", 3, "m", area="1F"),
            make_item("b2", "ZONE-1", 7, "m", area="2F"),
        ],
    )
    report = reconcile_boq(project)
    assert report["summary"]["multi_zone_splits"] == 1
    assert report["summary"]["quantity_conflicts"] == 0
    assert report["summary"]["duplicate_exact"] == 0
    assert report["summary"]["errors"] == 0
    assert report["groups"][0]["total_in_base"] == 10
    assert [i["severity"] for i in report["issues"]] == ["info"]


def test_duplicate_exact_is_warning(tmp_path: Path) -> None:
    project = make_project(
        tmp_path,
        [
            make_item("b1", "DUP-1", 4, "m", area="1F", description="设备基础"),
            make_item("b2", "DUP-1", 4, "m", area="1F", description="设备基础"),
        ],
    )
    report = reconcile_boq(project)
    assert report["summary"]["duplicate_exact"] == 1
    assert report["summary"]["warnings"] == 1
    assert report["summary"]["errors"] == 0
    issue = issues_by_code(report, "duplicate_exact")[0]
    assert issue["severity"] == "warning"
    assert issue["item_ids"] == ["b1", "b2"]
    assert issue["zone"] == "1F"


def test_same_code_zone_unit_different_quantity_is_conflict(tmp_path: Path) -> None:
    project = make_project(
        tmp_path,
        [
            make_item("b1", "CONF-1", 3, "m", area="1F", description="管段"),
            make_item("b2", "CONF-1", 5, "m", area="1F", description="管段"),
        ],
    )
    report = reconcile_boq(project)
    assert report["summary"]["quantity_conflicts"] == 1
    assert report["summary"]["errors"] == 1
    assert report["summary"]["duplicate_exact"] == 0
    issue = issues_by_code(report, "quantity_conflict")[0]
    assert issue["severity"] == "error"
    assert issue["item_ids"] == ["b1", "b2"]
    assert issue["zone"] == "1F"


def test_negative_quantity_is_invalid_quantity(tmp_path: Path) -> None:
    project = make_project(
        tmp_path,
        [make_item("b1", "NEG-1", -1, "m", area="1F")],
    )
    report = reconcile_boq(project)
    assert report["summary"]["errors"] == 1
    assert report["groups"][0]["total_in_base"] is None
    assert report["groups"][0]["status"] == "blocked"
    issue = issues_by_code(report, "invalid_quantity")[0]
    assert issue["severity"] == "error"
    assert issue["item_ids"] == ["b1"]


def test_missing_quantity_is_reported(tmp_path: Path) -> None:
    project = make_project(
        tmp_path,
        [make_item("b1", "MISSQ-1", _MISSING, "m", area="1F")],
    )
    report = reconcile_boq(project)
    assert issues_by_code(report, "quantity_missing")[0]["item_ids"] == ["b1"]
    assert report["groups"][0]["total_in_base"] is None
    assert report["summary"]["errors"] == 1


def test_nan_quantity_is_invalid_quantity(tmp_path: Path) -> None:
    project = make_project(
        tmp_path,
        [make_item("b1", "NAN-1", 1, "m", area="1F")],
    )
    text = (project / "data" / "boq_items.json").read_text(encoding="utf-8")
    (project / "data" / "boq_items.json").write_text(
        text.replace('"quantity": 1', '"quantity": NaN'), encoding="utf-8"
    )
    report = reconcile_boq(project)
    assert issues_by_code(report, "invalid_quantity")[0]["item_ids"] == ["b1"]
    assert report["groups"][0]["total_in_base"] is None


@pytest.mark.parametrize("bad_quantity", [True, "12"])
def test_bool_or_string_quantity_rejected_by_schema(
    tmp_path: Path, bad_quantity: object
) -> None:
    # boq-item schema 先于对账逻辑拦截布尔/字符串数量：
    # 断言对应 RegistryError 语义码，而不是静默当作有效数量。
    project = make_project(
        tmp_path,
        [make_item("b1", "BADQ-1", bad_quantity, "m", area="1F")],  # type: ignore[arg-type]
    )
    with pytest.raises(BoQReconcileError) as excinfo:
        reconcile_boq(project)
    assert excinfo.value.code == "registry_schema"
    assert "quantity" in str(excinfo.value.details.get("errors", []))


def test_code_normalization_groups_fullwidth_and_preserves_original(
    tmp_path: Path,
) -> None:
    project = make_project(
        tmp_path,
        [
            make_item("b1", "Ａ-１", 1000, "mm", area="1F"),
            make_item("b2", "A-1", 1, "m", area="2F"),
        ],
    )
    report = reconcile_boq(project)
    assert report["summary"]["groups"] == 1
    group = report["groups"][0]
    assert group["normalized_code"] == "A-1"
    # 分组用规范化编码，展示保留首条（按 item_id 排序）的原始编码。
    assert group["code"] == "Ａ-１"
    assert group["total_in_base"] == 2


def test_boq_items_missing_raises(tmp_path: Path) -> None:
    project = make_project(tmp_path, [make_item("b1", "X-1", 1, "m", area="1F")])
    (project / "data" / "boq_items.json").unlink()
    with pytest.raises(BoQReconcileError) as excinfo:
        reconcile_boq(project)
    assert excinfo.value.code == "boq_missing"


def test_units_missing_raises(tmp_path: Path) -> None:
    project = make_project(tmp_path, [make_item("b1", "X-1", 1, "m", area="1F")])
    (project / "data" / "units.json").unlink()
    with pytest.raises(BoQReconcileError) as excinfo:
        reconcile_boq(project)
    assert excinfo.value.code == "units_missing"


def test_boq_bad_json_raises_and_clears_stale_report(tmp_path: Path) -> None:
    project = make_project(tmp_path, [make_item("b1", "X-1", 1, "m", area="1F")])
    report_path = project / "analysis" / "boq-reconciliation.json"
    write_json(report_path, {"stale": True})
    (project / "data" / "boq_items.json").write_text(
        "{坏 json", encoding="utf-8"
    )
    with pytest.raises(BoQReconcileError) as excinfo:
        reconcile_boq(project)
    assert excinfo.value.code == "invalid_json"
    # 失败时旧报告已清理，不会把旧产物当作本次成功结果。
    assert not report_path.exists()


def test_report_replaces_stale_and_rerun_is_deterministic(tmp_path: Path) -> None:
    project = make_project(
        tmp_path,
        [
            make_item("b1", "PIPE-1", 1000, "mm", area="1F"),
            make_item("b2", "PIPE-1", 1, "m", area="2F"),
        ],
    )
    report_path = project / "analysis" / "boq-reconciliation.json"
    write_json(report_path, {"stale": True})

    first = reconcile_boq(project)
    assert read_json(report_path) == first
    assert "stale" not in read_json(report_path)

    second = reconcile_boq(project)
    stripped_first = {k: v for k, v in first.items() if k != "generated_at"}
    stripped_second = {k: v for k, v in second.items() if k != "generated_at"}
    assert stripped_first == stripped_second
    assert read_json(report_path) == second


def test_write_report_false_creates_no_file(tmp_path: Path) -> None:
    project = make_project(
        tmp_path,
        [make_item("b1", "PIPE-9", 2, "m", area="1F")],
    )
    report = reconcile_boq(project, write_report=False)
    assert report["groups"][0]["total_in_base"] == 2
    assert not (project / "analysis" / "boq-reconciliation.json").exists()
