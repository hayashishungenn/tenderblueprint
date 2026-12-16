"""S107 主路径接入联测：合成基线双模式同源 + 六域反例留痕。

覆盖：补遗两阶段（prepare 冻结/approve 更新/哈希失效/块重链）、
章序与矩阵页码对齐、承诺新值双模式同源且旧值不残留、材料
过期/串企业/缺件判定、身份泄漏注入定位且原件不变、检索
误召回显式计数。四支接口未到齐时只验可用性跟踪，不冒充通过。
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "e2e" / "s107_fusion_acceptance.py"
BASELINE = ROOT / "examples" / "s107-fusion-baseline" / "baseline.json"


def _load_script():
    spec = importlib.util.spec_from_file_location("s107_fusion_acceptance", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _typst_has_font(family: str) -> bool:
    exe = shutil.which("typst")
    if exe is None:
        return False
    proc = subprocess.run(
        [exe, "fonts"], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    return proc.returncode == 0 and family in (proc.stdout or "")


NEEDS_BUILD = pytest.mark.skipif(
    shutil.which("typst") is None
    or (shutil.which("pdftotext") is None and importlib.util.find_spec("pdfplumber") is None)
    or not (_typst_has_font("SimSun") and _typst_has_font("SimHei")),
    reason="需要 typst、pdftotext -bbox 或 pdfplumber 兜底与 SimSun/SimHei 做真实双模式构建",
)


def test_baseline_seed_is_synthetic_and_complete() -> None:
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert baseline["synthetic"] is True and baseline["draft"] is True
    assert baseline["formal_delivery"] is False
    assert baseline["bid_mode"] in ("bright", "anonymous")
    assert sum(item["weight"] for item in baseline["scoring_items"]) == 100
    assert {c["id"] for c in baseline["counterexamples"]} == {
        "CE-ADD-01", "CE-ORDER-01", "CE-COMMIT-01",
        "CE-MAT-01", "CE-LEAK-01", "CE-RETR-01",
        "CE-ALIAS-01", "CE-REORDER-01",
    }
    assert baseline["commitments"]["duration_calendar_days"] == 150
    assert baseline["commitments"]["duration_old_calendar_days"] == 180


def test_guard_rejects_repo_and_case_dirs(tmp_path) -> None:
    module = _load_script()
    with pytest.raises(ValueError, match="unsafe_cleanup"):
        module.guard_dest(ROOT / "examples" / "flow-hvac" / "sub")
    with pytest.raises(ValueError, match="unsafe_cleanup"):
        module.guard_dest(ROOT / "somewhere")


def test_no_build_flow_addendum_and_materials(tmp_path) -> None:
    module = _load_script()
    summary = module.run(tmp_path / "proj", build=False)
    checks = summary["checks"]
    assert checks["addendum_pending"]["pending_freezes_old"] is True
    approved = checks["addendum_approved"]
    assert approved["hash_changed"] is True
    assert approved["deleted_status"] == "missing_source"
    assert approved["old_superseded_by"] == approved["new_req_id"]
    assert checks["addendum_block_relink"]["new_req_linked"] is True
    assert checks["addendum_block_relink"]["deleted_unlinked"] is True
    residue = checks["old_value_residue"]
    assert residue["old_in_effective_now"] is False and residue["new_in_effective"] is True
    assert residue["old_in_effective_reqs"] == []
    assert residue["old_req_superseded_by"] == approved["new_req_id"]
    assert checks["materials"]["all_match"] is True
    assert checks["alias_units"]["all_match"] is True
    assert [r["verdict"] for r in checks["alias_units"]["rows"]] == [
        "conflict", "conflict", "consistent_after_conversion", "conflict", "unknown_unit"]
    assert checks["retrieval"]["q_hit"] is True
    assert checks["retrieval"]["q_misrecall_hit"] is False
    ckpt = checks["retrieval"]["checkpoint"]
    if ckpt["available"]:
        assert ckpt["resume_ok"] is True
        assert ckpt["mismatch_code"] == "checkpoint_mismatch"
        assert ckpt["duplicate_code"] == "checkpoint_duplicate"
    else:
        assert ckpt["reason"]
    # 接口可用性按环境自适应：基线环境四支未合入须显式 unavailable，
    # 整合树四支在场须真实可用；两种环境都不得静默冒充通过。
    for key, mod_name in (
        ("S103", "tenderblueprint.evaluation.writing_audit"),
        ("S104", "tenderblueprint.interchange.tender_materials"),
        ("S105", "tenderblueprint.requirements.scoring_outline"),
    ):
        entry = checks["fusion_interfaces"][key]
        present = importlib.util.find_spec(mod_name) is not None
        assert entry["available"] is present, (key, entry, present)
        if not present:
            assert "ModuleNotFoundError" in entry["reason"] or "No module named" in entry["reason"]
            assert checks["scoring_outline"]["available"] is False
            assert checks["writing_audit"]["available"] is False
    assert checks["fusion_interfaces"]["S106"]["available"] is True
    flow = checks["authoring_flow"]
    if flow["available"]:
        assert flow["skip_code"] == "outline_not_ready"
        assert flow["baseline_status"] == "rejected"
        assert flow["outline_status_after_reject"] == "pending_review"
        assert flow["downstream_stale"] is True
    else:
        assert flow["reason"]


@NEEDS_BUILD
def test_dual_mode_same_source_and_counterexamples(tmp_path) -> None:
    module = _load_script()
    summary = module.run(tmp_path / "proj", build=True)
    module.assert_baseline_summary(summary)
    checks = summary["checks"]
    assert checks["build"]["document_pages"] >= 1
    assert checks["build"]["visual_pages"] == 8
    assert checks["build"]["document_size"] == [595.28, 841.89]
    w, h = checks["build"]["visual_size"]
    assert abs(w - 960.0) < 1.0 and abs(h - 540.0) < 1.0
    assert checks["chapter_order"]["ok"] is True
    assert checks["commitment_values"]["labor_peak_present"] is True
    leak = checks["identity_leak"]
    assert leak["clean_hit_count"] == 0
    assert leak["injected_located"] is True
    assert leak["original_unchanged"] is True
    assert [s["exit"] for s in checks["pipeline"]["steps"]] == [0, 0, 0, 0]
    assert checks["pipeline"]["draft_manifest_present"] is True
    project = Path(summary["project"])
    assert (project / "build" / "document" / "main.pdf").is_file()
    assert (project / "build" / "visual" / "main.pdf").is_file()
    assert (project / "summary.json").is_file()


def test_fusion_module_probe_does_not_fake_availability() -> None:
    module = _load_script()
    for name in (
        "tenderblueprint.evaluation.writing_audit",
        "tenderblueprint.interchange.tender_materials",
        "tenderblueprint.requirements.scoring_outline",
    ):
        status = module._module_status(name)
        if status["available"]:
            assert status["public_callables"], name
        else:
            assert status["reason"], name
    # S106 检索模块当前在场，探针须如实报可用。
    assert module._module_status("tenderblueprint.distill.retrieval")["available"] is True
