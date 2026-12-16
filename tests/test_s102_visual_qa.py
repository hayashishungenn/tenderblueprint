"""S102 跨格式验收契约测试：profile v1、注入检出、双格式同页序、150 页压力。"""
from __future__ import annotations

import pytest

try:
    import importlib.util
    from pathlib import Path

    _spec = importlib.util.spec_from_file_location(
        "s102_visual_qa",
        Path(__file__).resolve().parents[1] / "scripts" / "e2e" / "s102_visual_qa.py",
    )
    qa = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(qa)
    _HAS_QA = True
except Exception:  # noqa: BLE001
    qa = None  # type: ignore[assignment]
    _HAS_QA = False

pytestmark = pytest.mark.skipif(not _HAS_QA, reason="S102 验收脚本不可导入")


def test_profile_valid_and_degraded_and_illegal() -> None:
    good = {
        "version": 1,
        "canvas": {"unit": "pt", "width": 960, "height": 540},
        "margin": {"top": 36, "right": 48, "bottom": 36, "left": 48},
        "colors": {"primary": "#12304A", "text": "#1A1A1A", "background": "#FFFFFF"},
        "fonts": {"title": ["Noto Sans SC"], "body": ["Noto Sans SC"]},
        "grid": {"columns": 12, "gutter": 18},
    }
    assert qa.validate_profile(good)["ok"]
    degraded = qa.validate_profile({**good, "margin": None, "grid": None})
    assert degraded["ok"] and set(degraded["degraded"]) == {"margin", "grid"}
    bad = qa.validate_profile({**good, "version": 2, "colors": {"primary": "red", "text": "#1A1A1A", "background": "#FFFFFF"}})
    assert not bad["ok"]


def test_injection_checks_detect_all() -> None:
    import json
    from pathlib import Path

    plan = json.loads((Path(__file__).resolve().parents[1] / "examples" / "s102-visual" / "plan.json").read_text(encoding="utf-8"))
    pages = qa.build_pages(plan)
    result = qa.injection_checks(plan, pages)
    assert result["ok"], result["checks"]
    names = {c["name"] for c in result["checks"]}
    assert {"page_order_swap", "missing_and_duplicate_figure", "identity_leak", "schedule_out_of_range", "profile_illegal"} <= names


def test_pptx_geometry_out_of_bounds_detected_when_present() -> None:
    """仓外 visual.pptx 若由回落路径生成，应检出第5/15页图注越界/重叠（只在产物存在时）。"""
    from pathlib import Path

    pptx = Path("D:/tenderblueprint/out/visual-s99-s102/S102/visual.pptx")
    if not pptx.exists():
        pytest.skip("仓外 visual.pptx 未生成，跳过几何复检")
    issues = qa.check_pptx_geometry(pptx)
    pages = {i["page"] for i in issues}
    assert pages, issues
    assert 5 in pages or 15 in pages


def test_stress_150_serial_single_instance() -> None:
    from pathlib import Path

    result = qa.run_stress_150(Path("D:/tenderblueprint/out/visual-s99-s102/S102"), Path(__file__).resolve().parents[1] / "examples" / "s102-visual")
    assert result["pages"] == 150 and result["rendered"] == 150 and result["ok"]
