"""S48 交接演练测试：地域切换、需求变化、历史复用、低负载、失败恢复（合成）。"""

import shutil
import subprocess

import pytest

from tenderblueprint.skill.drills import (
    failure_recovery_drill,
    low_load_drill,
    private_reuse_drill,
    region_switch_drill,
    requirement_change_drill,
)


def _typst_has_font(family: str) -> bool:
    exe = shutil.which("typst")
    if exe is None:
        return False
    try:
        proc = subprocess.run(
            [exe, "fonts"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60,
        )
    except Exception:
        return False
    return proc.returncode == 0 and family in (proc.stdout or "")


def test_region_switch_drill_passed():
    result = region_switch_drill()
    assert result["status"] == "passed", result
    js_sh = result["details"]["jiangsu_to_shanghai"]
    assert js_sh["from_location"] == "江苏"
    assert js_sh["to_location"] == "上海"
    assert js_sh["building_type_changed"] is True
    assert js_sh["standards"]["added"]  # S44 标准的合成标签差异
    assert js_sh["material_candidates"]["removed"]
    assert js_sh["scoring_changed"]
    assert js_sh["affected_pages"]
    sh_zj = result["details"]["shanghai_to_zhejiang"]
    assert sh_zj["to_location"] == "浙江"
    assert "SYN-C2" in str(sh_zj["scoring_changed"])


def test_requirement_change_drill_passed():
    result = requirement_change_drill()
    assert result["status"] == "passed", result
    details = result["details"]
    assert "outline_and_length" in details["page_limit_change"]["invalidated_steps"]
    assert "EV-MAT" in details["disable_material"]["expired_evidence_ids"]
    assert details["score_change"]["preserved_manual_edits"] == ["content_and_figures"]


def test_low_load_drill_passed(tmp_path):
    result = low_load_drill(tmp_path / "low")
    assert result["status"] == "passed", result
    assert result["details"]["template_usable_without_private"] is True


def test_private_reuse_drill_passed(tmp_path):
    existing = tmp_path / "reuse" / "workspace-original" / "keep.txt"
    existing.parent.mkdir(parents=True)
    existing.write_text("保留", encoding="utf-8")
    assert private_reuse_drill(tmp_path / "reuse")["status"] == "passed"
    result = private_reuse_drill(tmp_path / "reuse")
    assert existing.read_text(encoding="utf-8") == "保留"
    assert len(list((tmp_path / "reuse").glob("s48-*"))) == 2
    assert result["status"] == "passed", result
    assert result["details"]["original_disconnected"] is True
    assert result["details"]["revoked_refused"] is True
    assert result["details"]["public_leaks"] == []


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst 可执行文件")
@pytest.mark.skipif(not _typst_has_font("SimSun"), reason="需要 SimSun 字体（合成编译演练）")
def test_failure_recovery_drill_passed(tmp_path):
    result = failure_recovery_drill(tmp_path / "failure")
    assert result["status"] == "passed", result
    details = result["details"]
    assert details["compile_failure_detected"] is True
    assert details["previous_version_recoverable"] is True
    assert details["corrupt_detected"] is True
    assert details["last_good_recovered"] is True
