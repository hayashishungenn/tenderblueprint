"""S54 技术标实编与导出反例测试：合成案例实编 + 八项反例阻断（全部合成数据）。

覆盖 ``scripts/e2e/s54_trial.py`` 的复用接口：私有样本探针回退、双模式
组稿正文/图册实际内容对照（源文本逐块命中）、同一绑定计划的检查图册
（存在、页数与章节数一致、逐页来源/页码/检查项/待核字段与正文图册同源）、
任选/禁止工法裁决、补遗 10→6 后篡改 9、标准失效、撤销图源、摘要变化、
草稿误导出、编译失败恢复，以及报告脱敏（私有路径不泄漏）。Typst 编译
用例在无 typst/字体时 skip，不伪造页码通过。
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "e2e" / "s54_trial.py"

_spec = importlib.util.spec_from_file_location("s54_trial", SCRIPT)
assert _spec is not None and _spec.loader is not None
s54 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s54)


def _typst_font_output() -> str:
    exe = shutil.which("typst")
    if exe is None:
        return ""
    try:
        proc = subprocess.run(
            [exe, "fonts"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60,
        )
    except Exception:
        return ""
    return (proc.stdout or "") if proc.returncode == 0 else ""


_FONT_OUTPUT = _typst_font_output()
NEEDS_TYPST = pytest.mark.skipif(
    shutil.which("typst") is None
    or not any(f in _FONT_OUTPUT for f in ("SimSun", "Noto Serif SC", "Source Han Serif SC"))
    or not any(f in _FONT_OUTPUT for f in ("SimHei", "Noto Sans SC", "Source Han Sans")),
    reason="需要 typst 与至少一组可回退的中文字体（与 test_s26 同一口径）",
)


@pytest.fixture(scope="module")
def trial_base(tmp_path_factory) -> Path:
    base = tmp_path_factory.mktemp("s54") / "work"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _case(trial_base: Path, name: str) -> dict:
    fn = getattr(s54, f"case_{_CASE_FN[name]}")
    return fn(trial_base) if _CASE_FN[name] not in _PURE_CASES else fn()


_CASE_FN = {
    "alternative_choice": "alternative_choice",
    "forbidden_practice": "forbidden_practice",
    "addendum_10_to_6_tamper_9": "addendum_tamper",
    "standard_repealed_clause": "standard_expired",
    "revoked_figure_source": "revoked_figure_source",
    "standards_digest_change": "digest_change",
    "draft_as_formal_export": "draft_formal_export",
    "compile_failure_recovery": "compile_failure_recovery",
}
_PURE_CASES = {"alternative_choice", "standard_expired"}


# ---------------------------------------------------------------------------
# 私有样本探针：无授权+文字层双标记时回退合成案例，且不泄漏路径
# ---------------------------------------------------------------------------

def test_probe_fallback_when_no_authorized_text_layer(tmp_path) -> None:
    index = tmp_path / "index.json"
    entries = [
        {"readable_status": "readable", "ext": "pdf", "sha256": "a" * 64,
         "has_text_layer": True, "path_abs": "C:\\private\\should-not-leak.pdf"},
        {"readable_status": "readable", "ext": "docx", "sha256": "b" * 64,
         "authorized": True, "path_abs": "C:\\private\\should-not-leak2.docx"},
        {"readable_status": "readable", "ext": "pdf", "sha256": "c" * 64,
         "authorization": "granted", "text_layer": True},
    ]
    index.write_text(json.dumps({"entries": entries}), encoding="utf-8")
    probe = s54.probe_real_sample(index)
    assert probe["status"] == "available_but_not_auto_trialled"
    assert probe["authorized_with_text_layer"] == 1
    assert probe["real_trial_pending"] is True
    blob = json.dumps(probe, ensure_ascii=False)
    assert "should-not-leak" not in blob
    assert "path_abs" not in blob

    index.write_text(json.dumps({"entries": entries[:2]}), encoding="utf-8")
    probe2 = s54.probe_real_sample(index)
    assert probe2["status"] == "synthetic_fallback"
    assert probe2["authorized_with_text_layer"] == 0
    assert "合成案例" in probe2["reason"]

    missing = s54.probe_real_sample(tmp_path / "nope.json")
    assert missing["status"] == "synthetic_fallback"
    assert missing["real_trial_pending"] is True


# ---------------------------------------------------------------------------
# 合成实编基线：正文/图册实际内容对照与产物存在性
# ---------------------------------------------------------------------------

def test_happy_synth_trial_and_cross_check(trial_base) -> None:
    result = s54.run_happy_trial(trial_base, compile_pdf=False)
    assert result["ok"] is True
    assert result["complete"] is True
    assert result["blocked"] is False
    assert result["summary"]["mandatory_responded"] == result["summary"]["mandatory_total"]
    check = result["cross_check"]
    assert check["modes"] == ["document", "visual"]
    assert check["blocks_checked"] >= 10
    assert check["document_hits"] == check["blocks_checked"]
    assert check["visual_hits"] == check["blocks_checked"]
    assert check["misses"] == []
    assert check["page_basis"] != "compiled_pdf_backfill"
    out = trial_base / "happy"
    assert (out / "internal" / "coverage.json").is_file()
    assert (out / "internal" / "pending.json").is_file()
    assert (out / "internal" / "gaps.json").is_file()
    assert (out / "source" / "document" / "main.typ").is_file()
    assert (out / "source" / "visual" / "main.typ").is_file()
    assert (out / "source" / "document" / "chapters").is_dir()
    assert (out / "source" / "visual" / "pages").is_dir()
    assert result["check_album"]["pages_total"] >= 1
    assert result["check_album"]["chapter_count"] == 3


def _assert_check_album_same_source(happy: dict, out: Path) -> None:
    """检查图册与正文/图册同源：块集合、检查项原文、页数与章节数一致。"""
    ca = happy["check_album"]
    album = out / "check-album"
    assert album.is_dir()
    assert (album / "main.typ").is_file()
    assert (album / "check-album.json").is_file()
    index = json.loads((album / "check-album.json").read_text(encoding="utf-8"))
    assert index["draft_only"] is True
    assert index["formal_delivery"] is False
    assert index["pages_total"] == ca["pages_total"] == len(ca["page_records"])
    coverage = json.loads((out / "internal" / "coverage.json").read_text(encoding="utf-8"))
    declared = {
        b["qualified_id"]
        for chapter in coverage["chapters"] for b in chapter["blocks"]
    }
    checked = [q for rec in ca["page_records"] for q in rec["source_blocks"]]
    # 按章逐要求展开时同一块可跨要求重复引用（与 private_drafts 同口径），
    # 同源判据为唯一块集合与 coverage 声明完全一致，而非条目数相等。
    assert set(checked) == declared
    assert len(set(checked)) == len(declared)
    assert ca["chapter_count"] == len(coverage["chapters"]) == 3
    pages_by_chapter: dict[str, int] = {}
    for rec in ca["page_records"]:
        assert rec["title"]
        assert rec["chapter_id"]
        assert rec["kind"] == "inspection_record"
        assert rec["status"] == "待核"
        assert rec["item_count"] == len(rec["items"]) == len(rec["source_blocks"])
        assert 1 <= rec["item_count"] <= 3
        assert all(item.strip() for item in rec["items"])
        pages_by_chapter[rec["chapter_id"]] = pages_by_chapter.get(rec["chapter_id"], 0) + 1
    assert set(ca["chapter_pages"]) == set(pages_by_chapter)
    for chapter_id, count in pages_by_chapter.items():
        assert len(ca["chapter_pages"][chapter_id]) == count


def test_check_album_same_binding_without_compile(trial_base) -> None:
    out = trial_base / "happy"
    happy = s54.run_happy_trial(trial_base, compile_pdf=False)
    _assert_check_album_same_source(happy, out)
    assert happy["check_album"]["compiled"] is False
    assert not (out / "check-album/main.pdf").exists()


@NEEDS_TYPST
def test_check_album_compiled_pages_match_chapters(tmp_path) -> None:
    out = tmp_path / "base/happy"
    happy = s54.run_happy_trial(tmp_path / "base", compile_pdf=True)
    _assert_check_album_same_source(happy, out)
    ca = happy["check_album"]
    assert ca["compiled"] is True
    assert (out / "check-album/main.pdf").is_file()
    assert ca["pdf_pages"] == list(range(1, ca["pages_total"] + 1))
    for rec in ca["page_records"]:
        assert rec["pdf_page"] in ca["pdf_pages"]
        assert rec["pdf_page"] in ca["chapter_pages"][rec["chapter_id"]]
    from pypdf import PdfReader
    assert len(PdfReader(str(out / "check-album/main.pdf")).pages) == ca["pages_total"]


@NEEDS_TYPST
def test_happy_compile_backfills_actual_pages(tmp_path) -> None:
    result = s54.run_happy_trial(tmp_path / "base", compile_pdf=True)
    check = result["cross_check"]
    assert check["page_basis"] == "compiled_pdf_backfill"
    assert check["pdf_pages"].get("document", 0) >= 1
    assert check["pdf_pages"].get("visual", 0) >= 1
    assert check["page_counts"] == check["pdf_pages"]
    for req_id, pages in check["pages_by_req"].items():
        assert pages.get("document"), f"{req_id} 缺实际正文页码: {pages}"
        assert pages.get("visual"), f"{req_id} 缺实际图册页码: {pages}"
        assert all(1 <= p <= check["pdf_pages"]["document"] for p in pages["document"])
        assert all(1 <= p <= check["pdf_pages"]["visual"] for p in pages["visual"])
    assert (tmp_path / "base/happy/source/document/main.pdf").is_file()
    assert (tmp_path / "base/happy/source/visual/main.pdf").is_file()


# ---------------------------------------------------------------------------
# 五类业务反例
# ---------------------------------------------------------------------------

def test_alternative_or_allowed_and_only_fails(trial_base) -> None:
    case = _case(trial_base, "alternative_choice")
    assert case["blocked"] is True
    assert case["code"] == "conditional_unknown"
    assert case["source_pages"] == [7]
    assert case["or_status"] == "responded"
    assert case["and_status"] == "mandatory_gap"
    assert "conditional_unknown" in case["and_gap_codes"]


def test_forbidden_practice_blocked_and_absent_from_outputs(trial_base) -> None:
    case = _case(trial_base, "forbidden_practice")
    assert case["blocked"] is True
    assert case["code"] == "forbidden_practice_conflict"
    assert case["source_pages"] == [9]
    assert case["row_status"] == "mandatory_gap"
    assert case["banned_sentence_in_doc"] is False
    assert case["banned_sentence_in_visual"] is False
    assert "forbidden_practice_conflict" in case["gap_codes"]
    conflicts = json.loads(
        (trial_base / "forbidden/out/internal/conflicts.json").read_text(encoding="utf-8"))
    assert conflicts["unresolved"] == 1


def test_addendum_10_to_6_then_tamper_9_blocked(trial_base) -> None:
    case = _case(trial_base, "addendum_10_to_6_tamper_9")
    assert case["blocked"] is True
    assert case["code"] == "addendums_rejected"
    assert case["source_pages"] == [1, 2, 3]
    assert case["output_pages"]["addendum_locator_page"] == 2
    assert case["output_pages"]["tamper_claimed_page"] == 3
    assert case["leaf_text"] == "进度计划应包含6项工作内容"
    assert "excerpt_not_found" in case["tamper_codes"]
    assert case["tamper_commit_code"] == "addendums_rejected"
    assert "addendum_version_conflict" in case["fork_codes"]
    assert case["fork_commit_code"] == "addendums_rejected"
    reqs = json.loads(
        (trial_base / "addendum/project/data/requirements.json").read_text(encoding="utf-8"))
    leaf = next(r for r in reqs if r["text"] == "进度计划应包含6项工作内容")
    assert not leaf.get("superseded_by")
    assert all("9项" not in r["text"] for r in reqs)


def test_standard_repealed_clause_blocks_compose(trial_base) -> None:
    case = _case(trial_base, "standard_repealed_clause")
    assert case["blocked"] is True
    assert case["code"] == "standards_blocked"
    assert "repealed_clause_cited" in case["blockers"]


def test_revoked_figure_source_not_selected(trial_base) -> None:
    case = _case(trial_base, "revoked_figure_source")
    assert case["blocked"] is True
    assert case["code"] == "no_matching_module"
    assert case["source_pages"] == [12]
    assert "roof.waterproof" not in case["selected_modules"]
    assert "roof.waterproof" in (case["revoked_module_ids"] or [])
    assert case["row_status"] == "mandatory_gap"
    assert "no_matching_module" in case["req_roof_gap_codes"]


def test_standards_digest_change_blocks_formal_check(trial_base) -> None:
    case = _case(trial_base, "standards_digest_change")
    assert case["blocked"] is True
    assert case["code"] == "standards_blocked"
    assert case["baseline_code"] == ""
    assert "standards_binding_stale" in case["blockers"]


# ---------------------------------------------------------------------------
# 草稿误导出 + 编译失败恢复
# ---------------------------------------------------------------------------

def test_draft_as_formal_export_fail_closed(trial_base) -> None:
    case = _case(trial_base, "draft_as_formal_export")
    assert case["blocked"] is True
    assert case["code"] == "draft_workspace"
    assert case["source_pages"] == [4]
    assert case["draft_manifest_present"] is True
    assert case["draft"]["draft_only"] is True
    assert case["draft"]["formal_manifest"] is False
    assert case["draft"]["release_ready"] is False
    out = trial_base / "draft-export/out"
    assert (out / "internal" / "draft_manifest.json").is_file()
    coverage = json.loads((out / "internal" / "coverage.json").read_text(encoding="utf-8"))
    assert coverage["draft"]["draft_only"] is True
    assert coverage["layers"]["release_ready"] is False


def test_compile_failure_preserves_previous_output(trial_base) -> None:
    case = _case(trial_base, "compile_failure_recovery")
    assert case["blocked"] is True
    assert case["code"] == "compile_failed"
    assert case["previous_output_intact"] is True
    out = trial_base / "compile-recovery/out"
    assert (out / "internal" / "coverage.json").is_file()
    assert (out / "source" / "document" / "main.typ").is_file()


# ---------------------------------------------------------------------------
# 全流程编排：报告脱敏、私有路径不泄漏、仓内输出拒绝
# ---------------------------------------------------------------------------

def test_full_trial_report_sanitized(tmp_path) -> None:
    report = s54.run_trial(work_root=tmp_path / "private", compile_pdf=False,
                           index_path=tmp_path / "missing-index.json")
    assert report["all_reverse_blocked"] is True
    assert [c["name"] for c in report["reverse_cases"]] == s54.REVERSE_CASE_NAMES
    assert all(c["blocked"] for c in report["reverse_cases"])
    assert report["draft_only"] is True
    assert report["formal_delivery"] is False
    assert report["sample_probe"]["real_trial_pending"] is True
    assert report["happy"]["cross_check"]["misses"] == []
    assert report["happy"]["check_album"]["pages_total"] >= 1
    assert report["happy"]["check_album"]["chapter_count"] == 3
    saved = tmp_path / "private" / "s54-report.json"
    assert saved.is_file()
    text = saved.read_text(encoding="utf-8")
    assert str(tmp_path) not in text
    assert str(tmp_path).replace("\\", "/") not in text
    assert str(REPO_ROOT) not in text
    assert str(REPO_ROOT).replace("\\", "/") not in text
    for case in report["reverse_cases"]:
        # 摘要变化/编译失败类反例不对应招标源页，其余必须记录源页码；
        # 每一项都必须有明确阻断原因（不得无码无因）。
        assert case["code"] and case["reason"], case["name"]
        if case["name"] not in ("standards_digest_change", "compile_failure_recovery"):
            assert case["source_pages"], case["name"]


def test_repo_output_root_rejected() -> None:
    with pytest.raises(s54.TrialError) as exc:
        s54.private_workspace_root(REPO_ROOT / "out-s54-probe")
    assert exc.value.code == "unsafe_output"
