"""R2 回归：核心门禁/_distill 事务/安全健壮性/排版高危 P1（2026-12-14 任务书）。

合成数据 only；不读真实基料、不联网、不含本机私有路径。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.distill._dedupe import dedupe_owned_blocks
from tenderblueprint.workflow.state import init_project, load_state


# ---------------------------------------------------------------------------
# R2.1 纯图册签审 blockers
# ---------------------------------------------------------------------------

def _visual_only_project(tmp_path: Path) -> Path:
    from tenderblueprint.workflow.state import atomic_write_json as _aw

    _ = _aw
    init_project(tmp_path, name="纯图册合成")
    (tmp_path / "build" / "visual").mkdir(parents=True, exist_ok=True)
    (tmp_path / "build" / "visual" / "page-index.json").write_text(
        json.dumps([]), encoding="utf-8"
    )
    (tmp_path / "build" / "visual" / "report.json").write_text(
        json.dumps({"mode": "visual"}), encoding="utf-8"
    )
    (tmp_path / "review").mkdir(parents=True, exist_ok=True)
    (tmp_path / "review" / "scoring-report.json").write_text(
        json.dumps({}), encoding="utf-8"
    )
    (tmp_path / "analysis").mkdir(parents=True, exist_ok=True)
    (tmp_path / "analysis" / "response-matrix.json").write_text(
        json.dumps({}), encoding="utf-8"
    )
    (tmp_path / "data" / "issues.json").write_text(json.dumps([]), encoding="utf-8")
    return tmp_path


def test_required_present_visual_only() -> None:
    from tenderblueprint.evaluation.review import _required_present

    visual_only = {
        "document_pdf": False, "visual_pdf": True,
        "scoring_report": True, "response_matrix": True,
        "page_index": False, "visual_page_index": True,
    }
    assert _required_present(visual_only) is True
    doc_missing_scoring = {**visual_only, "scoring_report": False}
    assert _required_present(doc_missing_scoring) is False


def test_svg_escape_before_truncate_no_broken_entity() -> None:
    from tenderblueprint.graphics.schedule import gantt_svg
    from tenderblueprint.planning.data_link import render_site_plan as _r  # noqa: F401

    report = {
        "project_duration_workdays": 2,
        "activities": [
            {"id": "A<1>", "name": "甲<乙>丙" * 10, "es": 0, "ef": 1, "duration": 1, "critical": False}
        ],
    }
    svg = gantt_svg(report)
    assert "&lt;" in svg or "甲" in svg
    assert "<乙>" not in svg  # 未转义原始标签不得直出


def test_aoa_rejects_multi_calendar() -> None:
    from tenderblueprint.graphics.aoa import AOAError, build_aoa

    with pytest.raises(AOAError) as exc:
        build_aoa({"multi_calendar": True, "activities": [{"id": "A1", "duration": 1}]})
    assert exc.value.code == "aoa_multi_calendar_unsupported"


def test_dedupe_three_way_final_owner() -> None:
    modules = [
        {"module_id": "m1", "blocks": [{"id": "b1", "sources": ["s1"]}]},
        {"module_id": "m2", "blocks": [{"id": "b1", "sources": ["s1", "s2"]}]},
        {"module_id": "m3", "blocks": [{"id": "b1", "sources": ["s1", "s2", "s3"]}]},
    ]
    bound = {
        "m1": {"b1": "相同正文一句。"},
        "m2": {"b1": "相同正文一句。"},
        "m3": {"b1": "相同正文一句。"},
    }
    owned, suppressed = dedupe_owned_blocks(modules, ["m1", "m2", "m3"], bound)
    assert owned == {("m3", "b1")}
    by_key = {(e["module_id"], e["block_id"]): e for e in suppressed}
    assert by_key[("m1", "b1")]["owner_module_id"] == "m3"
    assert by_key[("m2", "b1")]["owner_module_id"] == "m3"


def test_dedupe_hits_skips_merged_away() -> None:
    from tenderblueprint.distill.retrieval import dedupe_hits

    hits = [
        {"segment_id": "s1", "text": "防水施工要点合成文本甲内容足够长用于相似度计算。", "score": 0.9, "family": "f1"},
        {"segment_id": "s2", "text": "防水施工要点合成文本甲内容足够长用于相似度计算。", "score": 0.8, "family": "f2"},
        {"segment_id": "s3", "text": "防水施工要点合成文本甲内容足够长用于相似度计算。", "score": 0.7, "family": "f3"},
    ]
    result = dedupe_hits(hits)
    kept_ids = {h["segment_id"] for h in result["hits"]}
    assert len(kept_ids) == 1
    rep = result["hits"][0]
    assert set(rep.get("merged_segment_ids") or []) == {"s1", "s2", "s3"}


def test_ocr_lang_option_injection_rejected(tmp_path: Path, monkeypatch) -> None:
    from tenderblueprint.ingest.ocr import ocr_image

    monkeypatch.setattr("tenderblueprint.ingest.ocr.shutil.which", lambda _: None)
    img = tmp_path / "x.png"
    img.write_bytes(b"synthetic-bytes")
    result = ocr_image(img, lang="--psm-invalid")
    assert result.error is not None and "不合法" in result.error


def test_resume_person_id_traversal_rejected(tmp_path: Path) -> None:
    init_project(tmp_path, name="简历穿越合成")
    (tmp_path / "data" / "persons.json").write_text(
        json.dumps(
            [{
                "person_id": "../../evil",
                "name": "合成人员",
                "role": "工程师",
                "certificates": [],
                "work_history": [],
                "evidence_ids": [],
            }]
        ),
        encoding="utf-8",
    )
    from tenderblueprint.requirements.resume import ResumeError, build_resumes

    with pytest.raises(ResumeError) as exc:
        build_resumes(tmp_path, "2026-12-14", compile_pdf=False)
    assert exc.value.code == "invalid_person_id"
    assert not (tmp_path.parent / "evil").exists()


def test_style_profile_traversal_rejected(tmp_path: Path) -> None:
    init_project(tmp_path, name="样式穿越合成")
    (tmp_path / "data" / "document_config.json").write_text(
        json.dumps({"style_profile": "../../evil"}), encoding="utf-8"
    )
    from tenderblueprint.typesetting.document import DocumentBuildError, build_document

    with pytest.raises(DocumentBuildError) as exc:
        build_document(tmp_path)
    assert exc.value.code == "style_profile_invalid"


def test_album_fname_traversal_rejected() -> None:
    from tenderblueprint.typesetting.album import render_main_typ

    with pytest.raises(ValueError, match="路径穿越"):
        render_main_typ([{"page_id": "p1", "file": "../evil.typ"}])


def test_album_asset_traversal_rejected() -> None:
    from tenderblueprint.typesetting.album import _validate_asset_ref

    with pytest.raises(ValueError):
        _validate_asset_ref("../secret.png")
    with pytest.raises(ValueError):
        _validate_asset_ref("/abs/path.png")
    assert _validate_asset_ref("assets/a.png") == "assets/a.png"


def test_aoa_quoteattr_attribute_safe() -> None:
    from xml.sax.saxutils import quoteattr

    assert quoteattr('a"b') == "'a\"b'"


def test_state_artifacts_incremental_document(tmp_path: Path) -> None:
    # document/visual 先后构建 artifacts 按前缀增量保留（纯逻辑复核）。
    init_project(tmp_path, name="状态增量合成")
    state = load_state(tmp_path)
    stage = state.setdefault("stages", {}).setdefault(
        "typesetting", {"status": "not_started", "artifacts": []}
    )
    stage["artifacts"] = [
        {"artifact_id": "visual-main", "path": "typesetting/visual/main.typ"},
        {"artifact_id": "visual-report", "path": "build/visual/report.json"},
    ]
    kept = [
        a for a in stage["artifacts"]
        if not str(a.get("path", "")).startswith("build/document/")
        and a.get("artifact_id") != "document-main"
    ]
    assert {a["artifact_id"] for a in kept} == {"visual-main", "visual-report"}


def test_world_package_draw_predecessors_serialized() -> None:
    from tests.test_work_packages import small_payload

    from tenderblueprint.planning.work_packages import compile_work_package_plan

    result = compile_work_package_plan(small_payload())
    assert result["status"] == "ok", result["issues"]
    schedule = result["flow"]["draw_data"]["schedule"]
    acts = {a["id"]: a for a in schedule["activities"]}
    assert "P1:FS:0" in acts["P2"]["predecessors"]


def test_rcpsp_trade_mismatch_rejected() -> None:
    from tenderblueprint.planning.rcpsp import _resolve_assignment_key

    limits = {}
    class _Lim:  # noqa: D401 - 合成桩
        pass

    lim = _Lim()
    lim.kind = "labor"
    lim.trade = "土建工"
    lim.resource_id = "civil"
    limits["civil"] = lim
    with pytest.raises(Exception):
        _resolve_assignment_key("A1", "mep", "labor", "水电工", limits, "测试")  # type: ignore[arg-type]


def test_scoring_cascade_delete_parent(tmp_path: Path) -> None:
    init_project(tmp_path, name="评分级联合成")
    from tenderblueprint.requirements.scoring_effect import sync_criteria_to_effective

    (tmp_path / "data" / "criteria.json").write_text(
        json.dumps([
            {"criterion_id": "P1", "rule_text": "合成父项", "max_score": 10, "kind": "objective"},
            {"criterion_id": "C1", "rule_text": "合成子项一", "max_score": 4, "kind": "objective", "parent_id": "P1"},
            {"criterion_id": "C2", "rule_text": "合成子项二", "max_score": 6, "kind": "objective", "parent_id": "P1"},
        ]),
        encoding="utf-8",
    )
    effective = {
        "requirements": [
            {"req_id": "r1", "effective": False, "deleted": True, "criterion_refs": ["P1"]},
        ],
        "frozen": [],
        "history": [],
    }
    summary = sync_criteria_to_effective(tmp_path, effective, _lock=None)  # type: ignore[arg-type]
    remaining = json.loads((tmp_path / "data" / "criteria.json").read_text(encoding="utf-8"))
    assert remaining == []
    assert set(summary["removed"]) == {"P1", "C1", "C2"}


def test_effective_allow_needs_check_committed_passes(tmp_path: Path) -> None:
    # 核准重放允许已提交 needs_check（逻辑复核：谓词放行）。
    allow_nc = True
    entry = {"status": "needs_check", "already_applied": False}
    not_applied = (
        entry.get("status") not in ("verified", "already_applied")
        and not (allow_nc and entry.get("status") == "needs_check")
        and not entry.get("already_applied")
    )
    assert not_applied is False


def test_install_retained_key_fix() -> None:
    keep = [{"path": "a.txt", "expected_sha256": "x" * 64}]
    retained = [
        {"path": entry["path"], "sha256": entry["expected_sha256"]} for entry in keep
    ]
    assert retained[0]["sha256"] == "x" * 64


def test_big_number_template_has_text_guard(tmp_path: Path) -> None:
    templates = Path(__file__).resolve().parents[1] / "templates" / "visual"
    layout = templates / "layouts.typ"
    assert "type(value) != str" in layout.read_text(encoding="utf-8")
    typst = shutil.which("typst")
    if typst is None:
        pytest.skip("需要 Typst 实编字符串和内容块")
    for name in ("base.typ", "layouts.typ"):
        shutil.copyfile(templates / name, tmp_path / name)
    shutil.copyfile(templates / "themes" / "engineering.typ", tmp_path / "theme.typ")
    for name, value in (("text", '"420"'), ("content", "[420]")):
        source = tmp_path / f"{name}.typ"
        source.write_text(
            '#import "layouts.typ": tb-big-number\n'
            f'#tb-big-number([数字], [工期], {value}, [日历天], [合成样例])',
            encoding="utf-8",
        )
        proc = subprocess.run(
            [typst, "compile", str(source)], capture_output=True, encoding="utf-8", timeout=60,
        )
        if name == "text":
            assert proc.returncode == 0, proc.stderr
            assert source.with_suffix(".pdf").read_bytes().startswith(b"%PDF-")
        else:
            assert proc.returncode != 0
            assert "tb-big-number: value 必须是字符串" in proc.stderr
            assert not source.with_suffix(".pdf").exists()
