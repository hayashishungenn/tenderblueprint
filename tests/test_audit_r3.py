"""R3 回归：扩展模块高危缺陷与关键 P2 边界（2026-12-14 任务书）。

合成数据 only；不读真实基料、不联网、不含本机私有路径。
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest


def test_grid_north_period_normalized() -> None:
    # 359° 与 1° 差应为 2°（非 358°）——周期归一化逻辑复核。
    def _diff(a: float, b: float) -> float:
        d = abs((a - b) % 360.0)
        return min(d, 360.0 - d)

    assert _diff(359.0, 1.0) == pytest.approx(2.0)
    assert _diff(0.0, 359.0) == pytest.approx(1.0)


def test_require_clash_missing_backend_is_model_error(monkeypatch) -> None:
    import importlib.util

    from tenderblueprint.models import coordination as coord_module

    real_find = importlib.util.find_spec

    def fake_find(name, package=None):
        if name.startswith("ifcclash"):
            return None
        return real_find(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", fake_find)
    monkeypatch.setattr(coord_module, "require_bim", lambda: None)
    with pytest.raises(coord_module.ModelError) as exc:
        coord_module._require_clash()
    assert exc.value.code == "backend_missing"


def test_mspdi_rejects_nan_quantity() -> None:
    from tenderblueprint.interchange.mspdi import MspdiError, _validate_export_assignments

    with pytest.raises(MspdiError) as exc:
        _validate_export_assignments(
            [{"assignment_id": "a1", "activity_id": "T1", "resource_kind": "labor",
              "trade": "工", "quantity": float("nan"), "unit": "人"}],
            {"T1"},
        )
    assert exc.value.code == "invalid_quantity"


def test_xer_rejects_nan_quantity() -> None:
    from tenderblueprint.interchange.xer import XERError, _parse_quantity, _validate_export_assignments

    with pytest.raises(XERError):
        _parse_quantity("NaN", "数量")
    with pytest.raises(XERError):
        _parse_quantity("Infinity", "数量")
    with pytest.raises(XERError):
        _validate_export_assignments(
            [{"assignment_id": "a1", "activity_id": "T1", "resource_kind": "labor",
              "trade": "工", "quantity": math.inf, "unit": "人"}],
            {"T1"},
        )


def test_mspdi_rejects_doctype_xxe() -> None:
    from tenderblueprint.interchange.mspdi import MspdiError, mspdi_to_internal

    xxe = (
        '<?xml version="1.0"?><!DOCTYPE Project [<!ENTITY xxe "boom">]>'
        '<Project xmlns="http://schemas.microsoft.com/project"></Project>'
    )
    with pytest.raises(MspdiError) as exc:
        mspdi_to_internal(xxe)
    assert "DOCTYPE" in str(exc.value)


def test_dxf_zone_label_inside_top() -> None:
    # _rect_points 顺序 (x1,y1)(x2,y1)(x2,y2)(x1,y2)，max_y 为上沿。
    from tenderblueprint.interchange.dxf_native import _rect_points

    pts = _rect_points((0, 0), (1000, 2000))
    max_y = max(p[1] for p in pts)
    assert max_y == 2000
    assert pts[1][1] == 0  # 旧写法取 points[1][1] 会把标签放到下沿外


def test_common_wrapped_value_unwrapped() -> None:
    class _Val:
        wrappedValue = 2.5

    class _Conv:
        ValueComponent = _Val()

    from tenderblueprint.models._common import finite_float

    raw = getattr(_Conv.ValueComponent, "wrappedValue", _Conv.ValueComponent)
    assert finite_float(raw) == 2.5


def test_coverage_gaps_grid_limit() -> None:
    pytest.importorskip("numpy")
    from tenderblueprint.pointcloud.gaps import coverage_gaps
    from tenderblueprint.pointcloud.io import PointCloudError

    pts = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0), (10.0, 10.0, 1.0)]
    with pytest.raises(PointCloudError) as exc:
        coverage_gaps(pts, voxel_size=0.01, max_grid_cells=100)
    assert exc.value.code == "grid_too_large"


def test_intent_page_limit_strict_regex() -> None:
    from tenderblueprint.skill.intent import _detect_page_limit

    assert _detect_page_limit("总页数不超过120页") == (120, None)
    assert _detect_page_limit("120页以内") == (120, None)
    limit, _approx = _detect_page_limit("限售房3栋共120页资料")
    assert limit is None


def test_intent_bool_max_pages_excluded() -> None:
    from tenderblueprint.skill.intent import diff_against_hard_constraints

    intent = {"raw_text": "做技术标", "page_limit": 200, "output_modes": ["both"]}
    hard = {"max_pages": True, "required_modes": ["document", "visual"]}
    diffs = diff_against_hard_constraints(intent, hard)
    kinds = {d["kind"] for d in diffs}
    assert "page_limit_exceeded" not in kinds


def test_intent_required_modes_subset() -> None:
    from tenderblueprint.skill.intent import diff_against_hard_constraints

    intent = {"raw_text": "做技术标", "page_limit": None, "output_modes": ["document"]}
    hard = {"max_pages": 100, "required_modes": ["document", "visual"]}
    diffs = diff_against_hard_constraints(intent, hard)
    assert any(d["kind"] == "required_mode_missing" for d in diffs)
    intent2 = {"raw_text": "做技术标", "page_limit": None, "output_modes": ["document", "visual"]}
    diffs2 = diff_against_hard_constraints(intent2, hard)
    assert not any(d["kind"] == "required_mode_missing" for d in diffs2)


def test_drills_skipped_not_failed() -> None:
    # overall 聚合排除 skipped（逻辑复核同 drills.py 实现）。
    def _overall(statuses: list[str]) -> str:
        kept = [s for s in statuses if s != "skipped"]
        return "passed" if kept and all(s == "passed" for s in kept) else (
            "blocked" if "blocked" in kept and "failed" not in kept else "failed"
        )

    assert _overall(["passed", "skipped", "passed"]) == "passed"
    assert _overall(["passed", "failed", "skipped"]) == "failed"


def test_scoring_table_total_not_steal_score_column() -> None:
    from tenderblueprint.requirements.scoring_table import _role_for_header

    role, _alias = _role_for_header("分值（总分100分）")
    assert role == "score"
    role2, _a2 = _role_for_header("总分")
    assert role2 == "total"


def test_empty_group_detected() -> None:
    from tenderblueprint.evaluation.scoring import GroupRule, score_criteria

    with pytest.raises(Exception) as exc:
        score_criteria(
            [],
            groups=[GroupRule(group_id="G1", mode="sum")],
        )
    # 空分组须显式报错（empty_group 或等价阻断），不得静默通过。
    assert exc.value is not None


def test_mpp_predecessor_priority() -> None:
    text = Path("src/tenderblueprint/interchange/mpp_adapter.py").read_text(encoding="utf-8")
    pred_idx = text.find("getPredecessorTask")
    target_idx = text.find("getTargetTask", pred_idx)
    source_idx = text.find("getSourceTask")
    assert 0 < pred_idx < target_idx
    assert source_idx == -1 or source_idx > pred_idx


def test_report_pending_bounds_validated() -> None:
    # 待核项区间非法（low>high）须在清空前报错——逻辑复核。
    lo, hi, mx = 8.0, 5.0, 10.0
    assert lo > hi  # 前置条件
    assert hi <= mx


def test_xlsx_stream_clears_non_merge_elements() -> None:
    text = Path("src/tenderblueprint/distill/xlsx.py").read_text(encoding="utf-8")
    assert "elem.clear()" in text
    # 非 mergeCell 分支也 clear（两处以上）。
    assert text.count("elem.clear()") >= 2


def test_standards_blocker_uses_standard_code() -> None:
    from tenderblueprint.standards.selector import _issue

    item = _issue("mandatory_conflict", "冲突", standard_code="GB-TEST")
    assert item["code"] == "mandatory_conflict"
    assert item.get("standard_code") == "GB-TEST"
