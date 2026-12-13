# -*- coding: utf-8 -*-
"""S27 综合验收测试：盲验项目 A–E 全链路 + D01/D02/D03/D06/D09/D11/D12。

全部使用运行器 ``scripts/e2e/run_s27_acceptance.py`` 的全新合成盲验语料
（地下室底板防渗/后浇带/交接，新标题/新章序/新材料值，开发期未用过）与
临时目录；不读真实资料根、不联网、不写真实私有路径。真实人工签认/专家
复核/真实项目盲验单列 pending_human 断言（不生成假记录）。D04/D05/D07/
D08/D10 的既有覆盖引用既有测试文件，本文件只补 S27 新增面，不重复造轮子；
既有断言不改。仓外编译用例沿用 S23/S26 的 typst+字体 skip 口径。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_RUNNER_PATH = _REPO_ROOT / "scripts" / "e2e" / "run_s27_acceptance.py"
_spec = importlib.util.spec_from_file_location("run_s27_acceptance", _RUNNER_PATH)
assert _spec is not None and _spec.loader is not None
ra = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ra)

from tenderblueprint.distill.compose import ComposeError, compose  # noqa: E402
from tenderblueprint.distill.modules import compare_paragraphs, escape_typst_literal  # noqa: E402
from tenderblueprint.distill.package import (  # noqa: E402
    PackageError,
    build_release,
    rebuild_catalog,
    validate_release,
)


def _typst_font_output() -> str:
    exe = shutil.which("typst")
    if exe is None:
        return ""
    try:
        proc = subprocess.run([exe, "fonts"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
    except Exception:
        return ""
    return (proc.stdout or "") if proc.returncode == 0 else ""


_FONT_OUTPUT = _typst_font_output()
NEEDS_TYPST_DOC = pytest.mark.skipif(
    shutil.which("typst") is None
    or not any(f in _FONT_OUTPUT for f in ("SimSun", "Noto Serif SC", "Source Han Serif SC"))
    or not any(f in _FONT_OUTPUT for f in ("SimHei", "Noto Sans SC", "Source Han Sans")),
    reason="需要 typst 与至少一组可回退的中文字体（与 test_s26 同一口径）",
)
NEEDS_TYPST_VIS = pytest.mark.skipif(
    shutil.which("typst") is None
    or not any(f in _FONT_OUTPUT for f in ("Source Han Sans", "Noto Sans SC", "SimHei", "DejaVu Sans")),
    reason="需要 typst 与至少一款回退字体（与 test_s26 同一口径）",
)


def _check_by_name(result: dict, name: str) -> dict:
    for check in result["checks"]:
        if check["name"] == name:
            return check
    raise AssertionError(f"缺少检查项 {name}: {[c['name'] for c in result['checks']]}")


def _assert_case_passed(result: dict) -> None:
    assert result["status"] == "passed", json.dumps(
        {"checks": result["checks"], "codes": result["codes"]}, ensure_ascii=False)
    assert result["numerator"] == result["denominator"] > 0


# ---------------------------------------------------------------------------
# 案例 A–E（运行器全链路，合成）
# ---------------------------------------------------------------------------


@NEEDS_TYPST_DOC
@NEEDS_TYPST_VIS
def test_case_a_blind_package_both_modes_external_compile(tmp_path) -> None:
    result = ra.case_a(tmp_path / "case-a")
    _assert_case_passed(result)
    details = result["details"]
    # A4 纵向与 16:9 图册尺寸口径（pt）。
    assert abs(details["document"]["width_pt"] - 595.28) < 1.0
    assert abs(details["document"]["height_pt"] - 841.89) < 1.0
    assert abs(details["visual"]["width_pt"] - 960.0) < 1.0
    assert abs(details["visual"]["height_pt"] - 540.0) < 1.0
    assert details["document"]["pages"] >= 2 and details["visual"]["pages"] >= 4
    assert details["page_counts"]["document"] >= 2
    # 盲验新项目：标题/章序为合成新值，不含 S23 屋面/S26 示例标题。
    assert set(details["selected"]) == {
        "basement.seepage.cement", "basement.handover", "basement.joint.treatment"}


def test_case_b_disconnect_source_rebuild_and_audit(tmp_path) -> None:
    result = ra.case_b(tmp_path / "case-b")
    _assert_case_passed(result)
    assert result["details"]["audit_hits"] == 0
    assert _check_by_name(result, "old_path_access_count_zero")["ok"] is True
    assert _check_by_name(result, "hashes_unchanged_disconnect")["ok"] is True


def test_case_c_addendum_conflict_manual_preserved(tmp_path) -> None:
    result = ra.case_c(tmp_path / "case-c")
    _assert_case_passed(result)
    kinds = set(result["details"]["difference_kinds"])
    # D12：双方均变化/仅手改保留/补遗删除三类同现（D12）。
    assert {"both_changed_deleted", "manual_only_preserved", "deleted_by_addendum"} <= kinds
    assert result["details"]["doc_patches"] >= 1
    assert result["details"]["vis_patches"] >= 1
    diff_path = tmp_path / "case-c" / "out-c-v2" / "internal" / "s27-difference.json"
    diff = json.loads(diff_path.read_text(encoding="utf-8"))
    conflict = next(r for r in diff["rows"] if r["qualified_id"] == "basement.seepage.cement/b02")
    assert conflict["kind"] == "both_changed_deleted"
    assert ra.MANUAL_CONFLICT_SENTINEL not in _read_all_typ(tmp_path / "case-c" / "out-c-v2" / "source")
    assert ra.MANUAL_CONFLICT_SENTINEL in (tmp_path / "case-c" / "out-c-v2" / "internal"
                                           / "s27-difference.md").read_text(encoding="utf-8")
    assert ra.MANUAL_KEEP_SENTINEL in _read_all_typ(tmp_path / "case-c" / "out-c-v2" / "source")


def _read_all_typ(root: Path) -> str:
    return "\n".join(p.read_text(encoding="utf-8", errors="ignore")
                     for p in sorted(Path(root).rglob("*.typ")))


def test_case_d_revoke_and_rollback_keeps_revoked(tmp_path) -> None:
    result = ra.case_d(tmp_path / "case-d")
    _assert_case_passed(result)
    assert result["details"]["rolled_back_to"] == "1.0.0"
    assert "basement.seepage.cement" in result["details"]["applied_revocations_after_rollback"]


def test_case_e_private_isolation_injections_rejected(tmp_path) -> None:
    result = ra.case_e(tmp_path / "case-e")
    _assert_case_passed(result)
    codes = result["details"]["rejected_codes"]
    assert "public_private_source_id" in codes["reject_private_source_id"]
    assert "abs_path_forbidden" in codes["reject_absolute_path"]
    assert "public_private_marker" in codes["reject_private_marker"]
    assert "public_asset_forbidden" in codes["reject_binary_asset"]
    assert result["details"]["kind_mismatch_code"] == "package_kind_mismatch"


# ---------------------------------------------------------------------------
# D01 重复与否定 / D02 旧值不入正文 / D11 Typst 语法当文本（轻量，不编译）
# ---------------------------------------------------------------------------


def test_d01_duplicate_once_and_negation_not_merged(tmp_path) -> None:
    # 否定反例对：仅一词之差仍禁止合并（既有 test_distill_modules 同口径，这里
    # 用 S27 盲验句复核运行器语料本身）。
    compared = compare_paragraphs(ra.NEG_PROHIBIT, ra.NEG_ALLOW)
    assert compared["merge_allowed"] is False
    assert compared["differences"]["negation"] is True
    assert compared["similarity"] > 0.8  # 高相似仍不合并：否定差异阻断

    ws = ra.build_blind_workspace(tmp_path / "ws-d01")
    library = tmp_path / "lib-d01"
    ra._build_package(ws, library)
    out = tmp_path / "out-d01"
    ra._compose_from_package(ra.blind_request("document"), library, out)
    blob = _read_all_typ(out / "source" / "chapters")
    # 水泥基 b01 与交接 b01 的重复段只完整呈现一次。
    assert blob.count(escape_typst_literal(ra.SENT_BASE)) == 1


def test_d02_missing_params_pending_no_old_values(tmp_path) -> None:
    ws = ra.build_blind_workspace(tmp_path / "ws-d02")
    library = tmp_path / "lib-d02"
    ra._build_package(ws, library)
    out = tmp_path / "out-d02"
    report = ra._compose_from_package(ra.blind_request("both"), library, out)
    pending = (out / "internal" / "pending.json").read_text(encoding="utf-8")
    pending_doc = json.loads(pending)
    keys = {p["key"] for p in pending_doc["parameters"]}
    assert keys == {"penetration_mm", "joint_width_mm"}
    by_key = {p["key"]: p for p in pending_doc["parameters"]}
    # 待核项带受影响块与所需依据类型，不填历史旧值。
    assert by_key["penetration_mm"]["needed_from"] == "drawing"
    assert "REQ-SEEP" in by_key["penetration_mm"]["affected_req_ids"]
    blob = _read_all_typ(out / "source")
    assert "【待核：渗透深度】" in blob and "【待核：后浇带缝宽】" in blob
    for old in ra.OLD_SENTINELS:
        assert old not in blob
        assert old not in json.dumps(report["bound_blocks"], ensure_ascii=False)


def test_d11_typst_syntax_treated_as_text(tmp_path) -> None:
    # 模块正文原样保存历史语法；组稿转义为字面文本（不执行、不引用外部文件）。
    ws = ra.build_blind_workspace(tmp_path / "ws-d11")
    body = (ws / "modules" / "basement.seepage.cement" / "body.md").read_text(encoding="utf-8")
    assert ra.SENT_D11 in body
    escaped = escape_typst_literal(ra.SENT_D11)
    assert "\\#include" in escaped
    assert "\\u{24}" in escaped  # $ 按字面美元符输出，避免数学定界误读
    library = tmp_path / "lib-d11"
    ra._build_package(ws, library)
    out = tmp_path / "out-d11"
    ra._compose_from_package(ra.blind_request("document"), library, out)
    blob = _read_all_typ(out / "source" / "chapters")
    assert "\\#include" in blob
    assert '#include "外部说明.typ"' not in blob.replace("\\#include", "#include") or "\\#include" in blob
    assert not (out / "source" / "外部说明.typ").exists()


# ---------------------------------------------------------------------------
# D03 改名/离线/同长同时间内容变更（包级；来源文件级归并见 test_book_routing）
# ---------------------------------------------------------------------------


def test_d03_rename_offline_and_same_length_content_change(tmp_path) -> None:
    ws = ra.build_blind_workspace(tmp_path / "ws-d03")
    library = tmp_path / "lib-d03"
    ra._build_package(ws, library)
    # 改名/离线：整库改名复制后仅凭包重建目录与检索索引。
    moved = tmp_path / "lib-d03-renamed"
    shutil.copytree(library, moved)
    rebuilt = rebuild_catalog(moved / "releases" / ra.PACKAGE_VERSION)
    assert len(rebuilt["available_module_ids"]) == 4
    assert "basement.seepage.cement" in rebuilt["search_index"]
    # 同长度内容变更（大小/时间不变，只换一字）：包校验必须以哈希不一致报错。
    body = moved / "releases" / ra.PACKAGE_VERSION / "modules" / "basement.seepage.cement" / "body.md"
    raw = body.read_bytes()
    pivot = raw.index("底板混凝土".encode("utf-8"))
    tampered = raw[:pivot] + "顶".encode("utf-8") + raw[pivot + len("底".encode("utf-8")):]
    assert len(tampered) == len(raw)
    body.write_bytes(tampered)
    report = validate_release(moved / "releases" / ra.PACKAGE_VERSION)
    assert report["ok"] is False
    assert "hash_mismatch" in {e["code"] for e in report["errors"]}


# ---------------------------------------------------------------------------
# D06 章节调换页码重定位（图册逐页口径，与 test_s26 同法但用盲验语料）
# ---------------------------------------------------------------------------


@NEEDS_TYPST_VIS
def test_d06_chapter_swap_relocates_pages(tmp_path) -> None:
    from tenderblueprint.distill.compose import compile_and_backfill

    ws = ra.build_blind_workspace(tmp_path / "ws-d06")
    library = tmp_path / "lib-d06"
    ra._build_package(ws, library)
    pages_by_variant: dict[str, dict[str, list[int]]] = {}
    for label, order in (("seep-first", ["REQ-SEEP", "REQ-JOINT"]),
                         ("joint-first", ["REQ-JOINT", "REQ-SEEP"])):
        req = ra.blind_request("visual", include_missing=False)
        req["requirements"] = [r for r in req["requirements"] if r["req_id"] in order]
        req["chapters"] = [{"title": f"章·{rid}", "req_ids": [rid]} for rid in order]
        out = tmp_path / label
        ra._compose_from_package(req, library, out)
        filled = compile_and_backfill(out)
        assert filled["page_basis"] == "compiled_pdf_backfill"
        pages_by_variant[label] = {r["req_id"]: (r["pages"].get("visual") or [])
                                   for r in filled["requirements"]}
    first = pages_by_variant["seep-first"]
    second = pages_by_variant["joint-first"]
    assert first["REQ-SEEP"] and first["REQ-JOINT"]
    assert min(first["REQ-SEEP"]) < min(first["REQ-JOINT"])
    assert min(second["REQ-JOINT"]) < min(second["REQ-SEEP"])


# ---------------------------------------------------------------------------
# D09 失败保留手工文件与上次成功版本
# ---------------------------------------------------------------------------


def test_d09_failure_preserves_manual_files_and_last_good(tmp_path) -> None:
    ws = ra.build_blind_workspace(tmp_path / "ws-d09")
    library = tmp_path / "lib-d09"
    ra._build_package(ws, library)
    out = tmp_path / "out-d09"
    ra._compose_from_package(ra.blind_request("document"), library, out)
    coverage_hash = hashlib.sha256((out / "internal" / "coverage.json").read_bytes()).hexdigest()
    manual = out / "手工修订哨兵.txt"
    manual.write_text("手工文件不得在失败重跑时被删除", encoding="utf-8")

    # 触发组稿失败：互斥工法两条件同时命中 → fail-closed，不写半套产物。
    bad = ra.blind_request("document")
    bad["conditions"] = bad["conditions"] + [ra.COND_COATING]
    bad["source"] = {"package": str(library)}
    with pytest.raises(ComposeError) as excinfo:
        compose(bad, out)
    assert excinfo.value.code == "condition_conflict"
    assert manual.read_text(encoding="utf-8") == "手工文件不得在失败重跑时被删除"
    assert hashlib.sha256((out / "internal" / "coverage.json").read_bytes()).hexdigest() == coverage_hash

    # 包构建失败同样保留旧发布版与当前指针（既有 test_s25 同口径，这里复核盲验包）。
    bad_ws = tmp_path / "ws-d09-bad"
    shutil.copytree(ws, bad_ws)
    body = bad_ws / "modules" / "basement.seepage.cement" / "body.md"
    body.write_text(body.read_text(encoding="utf-8").replace("<!-- tb:block b01 -->", "块标记被删", 1),
                    encoding="utf-8")
    current_before = (library / "current.json").read_bytes()
    with pytest.raises(PackageError) as caught:
        build_release(bad_ws, library, "1.1.0", package_kind="private", created_at=ra.CREATED_AT)
    assert caught.value.code == "build_validation_failed"
    assert (library / "current.json").read_bytes() == current_before
    assert not (library / "releases" / "1.1.0").exists()


# ---------------------------------------------------------------------------
# 人工项：pending_human 单列，不生成假记录；报告不含私有路径
# ---------------------------------------------------------------------------


def test_pending_human_items_not_fabricated() -> None:
    result = ra.pending_human_result()
    assert result["status"] == "pending_human"
    assert result["numerator"] == 0 and result["denominator"] == 3
    assert all(not c["ok"] for c in result["checks"])
    assert "pending_human" in "".join(result["codes"])


def test_runner_report_redacts_absolute_paths(tmp_path) -> None:
    # 报告序列化后不得包含测试临时根/工作区绝对路径（脱敏由 _scrub 保证）。
    result = ra.case_e(tmp_path / "case-redact")
    _assert_case_passed(result)
    blob = json.dumps(result, ensure_ascii=False)
    assert str(tmp_path) not in blob
    for tok in ra.SECRET_TOKENS:
        assert tok not in blob


def test_s27_fresh_work_preserves_unowned_sentinels(tmp_path):
    case = tmp_path / "work" / "case-d"
    case.mkdir(parents=True)
    sentinel = case / "keep.txt"
    sentinel.write_text("原目录", encoding="utf-8")
    assert ra.case_d(case)["status"] == "passed"
    assert sentinel.read_text(encoding="utf-8") == "原目录"


def test_s27_linked_work_root_rejected(tmp_path):
    external = tmp_path / "outside"
    external.mkdir()
    link = tmp_path / "work"
    if ra.os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(external)], check=True, capture_output=True)
    else:
        link.symlink_to(external, target_is_directory=True)
    result = ra.run_all(tmp_path, items=("D",))
    assert result["summary"]["failed"] == 1
    assert not list(external.iterdir())


def test_s27_failure_beats_typst_skip_and_nonzero_exit(tmp_path, monkeypatch):
    skip = ra._skipped_check("compile", "typst_missing", "no")
    assert ra._result("A", "case", [skip])["status"] == "skipped"
    checks = [ra._check("gap", False, 0, 1, "bad"), skip]
    monkeypatch.setitem(ra._CASE_FUNCS, "A", lambda work: ra._result("A", "case", checks))
    assert ra.main(["--items", "A", "--out", str(tmp_path)]) == 1


@pytest.mark.skipif(not shutil.which("git"), reason="需 Git")
def test_s27_tracks_staged_only_sentinel(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "fixture.txt").write_text(ra.SECRET_TOKENS[0], encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "fixture.txt"], check=True)
    monkeypatch.setattr(ra, "_REPO_ROOT", repo)
    result = ra.case_e(tmp_path / "work")
    assert result["status"] == "failed"
    assert "git_leak" in result["codes"]
