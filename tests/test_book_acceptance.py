"""S32 验收运行器测试：K01 计数/状态合计、K04 故障恢复、K06 双模式/回退、
K07 泄漏反例、K08 祖先检查逻辑（全部合成）；真实项只读冒烟或 pending。

真实配置/清册/OCR 缓存存在时执行只读冒烟（仅断言计数与状态，不写断言
真实文本）；缺失时 skip。人工对照/复核/视觉签认一律 pending，不代签。
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tenderblueprint.distill.book_contracts import page_id

_REPO_ROOT = Path(__file__).resolve().parents[1]
_RUNNER_PATH = _REPO_ROOT / "scripts" / "e2e" / "run_book_acceptance.py"

_spec = importlib.util.spec_from_file_location("run_book_acceptance", _RUNNER_PATH)
ra = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ra)

_SRC = "dst-aaaaaaaaaaaa"


def _synthetic_inventory() -> dict:
    return {
        "books": [
            {"root_id": "b01", "rel_path": "synthetic/a.pdf", "source_id": _SRC,
             "sha256": "a" * 64, "category": "readable", "page_count": 2},
            {"root_id": "b01", "rel_path": "synthetic/placeholder.pdf", "source_id": None,
             "sha256": None, "category": "placeholder", "page_count": 0},
            {"root_id": "b01", "rel_path": "synthetic/encrypted.pdf", "source_id": None,
             "sha256": None, "category": "encrypted", "page_count": 0},
        ],
        "pages": [
            {"page_id": page_id(_SRC, 1), "source_id": _SRC, "root_id": "b01",
             "page_no": 1, "status": "native_ok", "routing": {}, "blocks": []},
            {"page_id": page_id(_SRC, 2), "source_id": _SRC, "root_id": "b01",
             "page_no": 2, "status": "ocr_pending", "routing": {}, "blocks": []},
            {"page_id": page_id(_SRC, 3), "source_id": _SRC, "root_id": "b01",
             "page_no": 3, "status": "blank", "routing": {}, "blocks": []},
        ],
        "summary": {"totals": {"pages": 3}},
    }


def _synthetic_previous() -> dict:
    return {
        "books": [
            {"root_id": "b01", "rel_path": "synthetic/old.pdf", "source_id": "dst-bbbbbbbbbbbb",
             "sha256": "b" * 64, "category": "readable", "page_count": 1},
        ],
    }


def _sample_dict(*, per_root: int = 12, roots: int = 4, books: int = 3) -> dict:
    out_roots = {}
    for r in range(roots):
        root_id = f"b0{r + 1}"
        selected = [
            {"page_id": f"dst-{root_id}-{j % books}#p{j + 1}", "source_id": f"dst-{root_id}-{j % books}",
             "root_id": root_id, "page_no": j + 1, "status": "ocr_pending",
             "category": "body", "categories": ["body"]}
            for j in range(per_root)
        ]
        out_roots[root_id] = {
            "target": per_root, "selected_count": per_root,
            "books_available": books, "books_covered": books,
            "meets_two_books": books >= 2, "unfilled_categories": [],
            "selected": selected,
        }
    return {"per_root_target": per_root, "total_selected": per_root * roots, "roots": out_roots}


def _all_ids(sample: dict) -> set[str]:
    ids = set()
    for entry in sample["roots"].values():
        ids.update(s["page_id"] for s in entry["selected"])
    return ids


# ---------------------------------------------------------------------------
# K01：计数 / 状态合计 / 异常分类 / 差分
# ---------------------------------------------------------------------------


def test_k01_synthetic_counts_status_totals_and_diff():
    result = ra.evaluate_k01_inventory(
        _synthetic_inventory(), expected_files=3, expected_pages=3,
        previous=_synthetic_previous())
    assert result["status"] == "passed"
    assert result["details"]["files"] == 3
    assert result["details"]["pages"] == 3
    counts = result["details"]["page_status_counts"]
    assert sum(counts.values()) == 3
    assert counts["native_ok"] == 1 and counts["ocr_pending"] == 1 and counts["blank"] == 1
    assert result["details"]["anomalies"]["placeholder"] == 1
    assert result["details"]["anomalies"]["encrypted"] == 1
    # 增删改差分如实报告：上一份 1 件已删除、现行另有新增。
    assert result["details"]["diff"]["removed"] == 1
    assert result["details"]["diff"]["added"] >= 1
    assert result["denominator"] > 0 and result["numerator"] == result["denominator"]


def test_k01_status_total_mismatch_fails():
    inventory = _synthetic_inventory()
    inventory["summary"]["totals"]["pages"] = 99  # 声明页数与状态合计不符
    result = ra.evaluate_k01_inventory(inventory, expected_files=3, expected_pages=3)
    assert result["status"] == "failed"
    assert "book_page_status_invalid" in result["codes"]


def test_k01_expected_mismatch_and_missing_expected_not_passed():
    mismatched = ra.evaluate_k01_inventory(_synthetic_inventory(), expected_files=42, expected_pages=18822)
    assert mismatched["status"] == "failed"
    assert "k01_files_mismatch" in mismatched["codes"]
    missing = ra.evaluate_k01_inventory(_synthetic_inventory())
    assert missing["status"] == "failed"
    assert "k01_expected_not_provided" in missing["codes"]


def test_k01_duplicate_and_escape_rel_paths_are_classified():
    inventory = _synthetic_inventory()
    inventory["books"][0]["rel_path"] = "../outside.pdf"  # 越界相对路径
    result = ra.evaluate_k01_inventory(inventory, expected_files=3, expected_pages=3)
    assert result["status"] == "failed"
    check = next(c for c in result["checks"] if c["name"] == "book_rel_paths_within_root")
    assert check["ok"] is False


# ---------------------------------------------------------------------------
# K02 / K03：结构与指标判定（零分母不得通过）
# ---------------------------------------------------------------------------


def test_k02_structure_ok_partial_coverage_pending_then_full_passed():
    sample = _sample_dict()
    all_ids = _all_ids(sample)
    # 覆盖一半（含每根 6 页）→ pending（未识别页不伪造通过）。
    partial = {pid for pid in all_ids if pid.endswith(tuple(str(i) for i in range(1, 7)))}
    result = ra.evaluate_k02_sample(sample, partial)
    assert result["status"] == "pending_human"
    assert result["details"]["total_selected"] == 48
    assert result["details"]["ocr_covered"] == len(partial)
    full = ra.evaluate_k02_sample(sample, all_ids)
    assert full["status"] == "passed"
    assert full["details"]["ocr_covered"] == 48


def test_k02_broken_structure_failed():
    sample = _sample_dict(per_root=11)
    result = ra.evaluate_k02_sample(sample, _all_ids(sample))
    assert result["status"] == "failed"
    assert "k02_sample_structure_invalid" in result["codes"]


def test_k03_synthetic_good_records_pass_and_zero_denominator_pending():
    good = [{
        "reference": "屋面防水层应平整干燥",
        "hypothesis": "屋面防水层应平整干燥",
        "figure_correct": 19, "figure_total": 20,
        "table_ref": [["项目", "要求"], ["甲", "乙"]],
        "table_hyp": [["项目", "要求"], ["甲", "乙"]],
        "key_checks": [True, True],
    }]
    result = ra.evaluate_k03_records(good)
    assert result["status"] == "passed"
    assert result["details"]["cer"] == 0.0
    empty = ra.evaluate_k03_records([])
    assert empty["status"] == "pending_human"
    assert empty["details"]["cer"] is None
    # CER 分母为零的检查不得判通过。
    cer_check = next(c for c in empty["checks"] if c["name"] == "cer_le_threshold")
    assert cer_check["ok"] is False and cer_check["code"] == "zero_denominator"


def test_k03_key_item_false_blocks_and_table_span_mismatch_counts_wrong():
    bad_key = [{
        "reference": "附加层宽度不得小于250mm",
        "hypothesis": "附加层宽度不得小于250mm",
        "figure_correct": 20, "figure_total": 20,
        "table_ref": [["甲"]], "table_hyp": [["甲"]],
        "key_checks": [True, False],
    }]
    result = ra.evaluate_k03_records(bad_key)
    assert result["status"] == "failed"
    span = [{
        "reference": "表格行", "hypothesis": "表格行",
        "figure_correct": 20, "figure_total": 20,
        "table_ref": [[{"text": "甲", "rowspan": 2, "colspan": 1}]],
        "table_hyp": [[{"text": "甲", "rowspan": 1, "colspan": 1}]],
        "key_checks": [True],
    }]
    result2 = ra.evaluate_k03_records(span)
    assert result2["status"] == "failed"  # 跨度不一致 → 单元格正确率 0


def test_k03_existing_ocr_without_human_reference_is_pending(tmp_path):
    result = ra.run_k03(human_reference=None, cache_dir=tmp_path / "no-cache", out_dir=tmp_path)
    assert result["status"] == "pending_human"
    assert "pending_human_reference" in result["codes"]
    assert result["details"]["cer"] is None


# ---------------------------------------------------------------------------
# K04 故障恢复（合成页 + 注入假传输）
# ---------------------------------------------------------------------------


def test_k04_fault_recovery_synthetic(tmp_path):
    result = ra.evaluate_k04(tmp_path / "k04")
    assert result["status"] == "passed", [
        (c["name"], c["code"]) for c in result["checks"] if not c["ok"]
    ]
    names = {c["name"] for c in result["checks"]}
    for expected in ("service_down_isolated_and_classified", "timeout_isolated_and_classified",
                     "empty_response_isolated_others_pass", "duplicate_block_and_resubmit_deduped",
                     "corrupt_cache_reported_no_rerun", "disk_full_pauses_batch",
                     "cancel_then_resume_zero_recall_hash_invariant",
                     "original_bytes_hash_unchanged"):
        assert expected in names
    assert result["numerator"] == result["denominator"]


# ---------------------------------------------------------------------------
# K05 卡片盲验结构断言（仍 pending_human）
# ---------------------------------------------------------------------------


def test_k05_structural_assertions_pass_but_pending_human():
    result = ra.evaluate_k05()
    assert result["status"] == "pending_human"
    assert result["details"]["themes"] == ["defects", "protection", "rainy", "roof"]
    assert result["details"]["cases_per_theme"] == 3
    assert result["details"]["structural_passed"] == result["details"]["structural_total"] == 21
    injected = [c["name"] for c in result["checks"] if c["name"].startswith("inject_")]
    assert len(injected) == 5


# ---------------------------------------------------------------------------
# K06 双模式与回退（合成招标 + 仓外编译）
# ---------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst 才能编译双模式 PDF")
def test_k06_dual_mode_compile_and_rollback(tmp_path):
    result = ra.evaluate_k06(tmp_path / "k06")
    assert result["status"] == "pending_human"  # 机器检查过、人工视觉未签认
    assert "pending_human_visual" in result["codes"]
    check_names = {c["name"] for c in result["checks"]}
    assert "rollback_restores_previous_catalog_and_refs" in check_names
    assert "four_pdfs_compiled_outside_repo" in check_names
    assert all(c["ok"] for c in result["checks"]), [
        (c["name"], c["code"]) for c in result["checks"] if not c["ok"]
    ]
    pdfs = result["details"]["pdfs"]
    assert set(pdfs) == {"a-document", "a-visual", "b-document", "b-visual"}
    for key in ("a-document", "b-document"):
        assert abs(pdfs[key]["width_pt"] - 595.28) <= 2.0
        assert abs(pdfs[key]["height_pt"] - 841.89) <= 2.0
        assert pdfs[key]["pages"] >= 1 and pdfs[key]["key_text_present"] is True
    for key in ("a-visual", "b-visual"):
        assert abs(pdfs[key]["width_pt"] - 960.0) <= 1.0
        assert abs(pdfs[key]["height_pt"] - 540.0) <= 1.0
        assert pdfs[key]["pages"] >= 1 and pdfs[key]["key_text_present"] is True


# ---------------------------------------------------------------------------
# K07 公开边界（正例 + 故意注入反例）
# ---------------------------------------------------------------------------


def test_k07_scanner_clean_positive_and_injected_negative(tmp_path):
    clean = tmp_path / "clean.md"
    clean.write_text("# 合成公开示例\n屋面防水做法合成说明。\n", encoding="utf-8", newline="\n")
    dirty = tmp_path / "dirty.md"
    dirty.write_text("S32-INJECTED-PRIVATE-MARKER\n", encoding="utf-8", newline="\n")
    markers = ("S32-INJECTED-PRIVATE-MARKER",)
    assert ra.scan_text_for_leaks(clean.read_text(encoding="utf-8"), private_markers=markers) == []
    hits = ra.scan_text_for_leaks(dirty.read_text(encoding="utf-8"), private_markers=markers)
    assert hits and hits[0]["pattern"] == "private_marker_exact"
    # 绝对路径模式同样检出，且发现只报模式名与行号。路径字面量运行时构造，
    # 避免测试夹具源码本身带有盘符绝对路径而触发公开边界扫描误判。
    fake_abs = "见 " + "C:" + chr(92) + "private" + chr(92) + "secret.pdf\n"
    hits2 = ra.scan_text_for_leaks(fake_abs)
    assert hits2 and hits2[0]["pattern"] == "abs_windows_path"

    clean_result = ra.evaluate_k07(tmp_path, extra_scan_paths=(clean,),
                                  work_dir=tmp_path / "w1", out_dir=tmp_path)
    assert clean_result["status"] == "passed"
    assert clean_result["details"]["findings"] == []
    dirty_result = ra.evaluate_k07(tmp_path, extra_scan_paths=(dirty,),
                                   private_markers=markers, work_dir=tmp_path / "w2",
                                   out_dir=tmp_path)
    assert dirty_result["status"] == "failed"
    assert dirty_result["details"]["findings_total"] >= 1
    # 发现记录不得回显命中原文。
    assert "S32-INJECTED-PRIVATE-MARKER" not in json.dumps(dirty_result["details"], ensure_ascii=False)


# ---------------------------------------------------------------------------
# K08 祖先检查逻辑（临时合成仓库，退出码为真实结果）
# ---------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=60)
    assert proc.returncode == 0, f"git {' '.join(args)} 失败: {(proc.stderr or '')[:500]}"
    return (proc.stdout or "").strip()


def test_k08_ancestor_logic_in_synthetic_repo(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("需要 git")
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "s32-test@example.invalid")
    _git(repo, "config", "user.name", "S32 合成测试")
    (repo / "seed.txt").write_text("seed\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "基线（合成）")
    # 四条交付分支：各自一个不在 main 上的空提交。
    branch_map = {}
    for label, branch in (("S28", "codex/s28-book-routing"), ("S29", "codex/s29-book-ocr"),
                          ("S30", "codex/s30-book-cards"), ("S31", "codex/s31-book-skill")):
        _git(repo, "branch", branch)
        branch_map[label] = branch
    for label, branch in (("S28", "codex/s28-book-routing"), ("S29", "codex/s29-book-ocr"),
                          ("S30", "codex/s30-book-cards"), ("S31", "codex/s31-book-skill")):
        _git(repo, "worktree", "add", str(tmp_path / f"wt-{label}"), branch)
        _git(tmp_path / f"wt-{label}", "commit", "--allow-empty", "-m", f"功能（合成 {label}）")
    # 整合分支：依次四条整合提交（均不在 main 上）。
    _git(repo, "branch", "codex/s28-s32-integration")
    _git(repo, "worktree", "add", str(tmp_path / "wt-int"), "codex/s28-s32-integration")
    for label in ("S28", "S29", "S30", "S31"):
        _git(tmp_path / "wt-int", "commit", "--allow-empty", "-m", f"整合 {label}（合成）")
    branch_map["S32"] = "codex/s32-book-acceptance"
    _git(repo, "branch", "codex/s32-book-acceptance", "codex/s28-s32-integration")
    branch_map["integration"] = "codex/s28-s32-integration"

    result = ra.evaluate_k08(repo, branch_map=branch_map)
    # 结构（分支/worktree/整合提交/祖先检查已执行）齐备，但 main 未合入 → pending。
    assert result["status"] == "pending_human"
    assert result["details"]["ancestor_checked_total"] == 8
    assert result["details"]["ancestor_of_main"] == 0
    assert result["details"]["ancestor_of_integration"] == 4
    for entry in result["details"]["ancestor_checks"]:
        assert entry["ancestor_main_exit"] == 1  # 真实退出码，不得伪造 0
    # 切到已合入参照（整合分支）后，整合提交应判祖先为真。
    result_int = ra.evaluate_k08(repo, branch_map=branch_map, main_ref="codex/s28-s32-integration")
    int_entries = [e for e in result_int["details"]["ancestor_checks"]
                   if e["label"].startswith("integration-")]
    assert int_entries and all(e["ancestor_of_main"] is True for e in int_entries)


# ---------------------------------------------------------------------------
# CLI 与真实只读冒烟
# ---------------------------------------------------------------------------


def test_cli_k05_writes_reports_and_refuses_repo_out(tmp_path):
    out = tmp_path / "reports"
    code = ra.main(["--items", "K05", "--out", str(out)])
    assert code == 0
    payload = json.loads((out / "book-acceptance.json").read_text(encoding="utf-8"))
    assert payload["items"][0]["id"] == "K05"
    assert payload["items"][0]["status"] == "pending_human"
    markdown = (out / "book-acceptance.md").read_text(encoding="utf-8")
    assert "K05" in markdown and "pending_human" in markdown
    # 仓库内输出默认拒绝。
    repo_out = _REPO_ROOT / "_s32_should_not_be_created"
    code2 = ra.main(["--items", "K05", "--out", str(repo_out)])
    assert code2 == 2
    assert not repo_out.exists()


def _default_private_paths() -> tuple[Path, Path, Path, Path]:
    config = ra._default_config_path()
    workspace = ra._default_workspace(config)
    return config, workspace / "s28" / "inventory.json", workspace / "s29" / "state.json", workspace / "s29" / "cache"


def test_real_k01_readonly_smoke_when_private_inventory_exists(tmp_path):
    config, inventory_path, _state, _cache = _default_private_paths()
    if not config.is_file() or not inventory_path.is_file():
        pytest.skip("真实书籍配置/清册缺失，跳过只读冒烟（不以合成冒充真实）")
    result = ra.run_k01(config_path=config, inventory_path=inventory_path, rebuild=False,
                        expected_files=42, expected_pages=18822, previous_path=None,
                        out_dir=tmp_path)
    assert result["status"] == "passed"
    assert result["details"]["files"] == 42
    assert result["details"]["pages"] == 18822
    assert sum(result["details"]["page_status_counts"].values()) == 18822


def test_real_k02_k03_pending_when_private_ocr_cache_exists(tmp_path):
    config, inventory_path, state_path, cache_dir = _default_private_paths()
    if not state_path.is_file():
        pytest.skip("真实 OCR 状态缺失，跳过 K02/K03 只读检查（不伪造通过）")
    workspace = ra._default_workspace(config)
    sample_path = workspace / "s28" / "sample.json"
    result_k02 = ra.run_k02(config_path=config, inventory_path=inventory_path,
                            sample_path=sample_path, cache_dir=cache_dir,
                            state_path=state_path, out_dir=tmp_path)
    assert result_k02["details"]["total_selected"] == 48
    assert result_k02["status"] in ("pending_human", "passed")
    assert result_k02["details"]["ocr_cache_pages_ok"] >= 1
    result_k03 = ra.run_k03(human_reference=None, cache_dir=cache_dir, out_dir=tmp_path)
    assert result_k03["status"] == "pending_human"
    assert result_k03["details"]["cer"] is None


def test_book_fresh_work_preserves_unowned_dirs_and_rejects_links(tmp_path):
    target = tmp_path / "unrelated"
    target.mkdir()
    sentinel = target / "previous"
    sentinel.write_text("保留", encoding="utf-8")
    assert ra.evaluate_k04(target)["status"] == "passed"
    assert sentinel.read_text(encoding="utf-8") == "保留"
    link = tmp_path / "_work"
    if ra.os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="链接"):
        ra.evaluate_k04(link / "k04")
    assert not (target / "k04").exists()


def _bound_ocr_fixture(tmp_path):
    from tenderblueprint.distill.book_ocr import CACHE_SCHEMA_VERSION

    cache = tmp_path / "cache"
    cache.mkdir()
    sample = _sample_dict()
    states, references = {}, []
    for r, root in enumerate(sample["roots"].values()):
        for i, row in enumerate(root["selected"]):
            digest = f"{r * 2 + (i % 2):x}" * 64
            source = ra.book_source_id(digest)
            pid = page_id(source, row["page_no"])
            row.update(source_id=source, page_id=pid, split="holdout" if i < 4 else "debug")
            key = f"{len(states) + 1:064x}"
            entry = {"page_id": pid, "cache_key": key, "status": "ocr_ok"}
            states[pid] = entry
            payload = dict(entry, schema_version=CACHE_SCHEMA_VERSION, model=ra.MODEL, region="full",
                           source_id=source, file_sha256=digest, page_no=row["page_no"],
                           blocks=[{"kind": "caption", "text": "图1 屋面"},
                                   {"kind": "table_row", "text": "甲", "cells": ["甲"]}])
            (cache / (key + ".json")).write_text(json.dumps(payload), encoding="utf-8")
            if i < 4:
                references.append({"page_id": pid, "reference": "图1 屋面 甲", "key_checks": [True],
                                   "figures": [{"figure_no": "图1", "caption": "屋面"}],
                                   "table_ref": [["甲"]]})
    for file, data in [("sample", sample), ("state", {"pages": states}), ("reference", references)]:
        (tmp_path / f"{file}.json").write_text(json.dumps(data), encoding="utf-8")
    return dict(cache_dir=cache, state_path=tmp_path / "state.json",
                sample_path=tmp_path / "sample.json", out_dir=tmp_path)


def test_ocr_state_selects_exact_version_and_rejects_orphans(tmp_path):
    params = _bound_ocr_fixture(tmp_path)
    cache = params["cache_dir"]
    first = cache / (f"{1:064x}" + ".json")
    old = json.loads(first.read_text(encoding="utf-8"))
    old.update(cache_key="f" * 64, blocks=[{"text": "旧版"}])
    (cache / ("f" * 64 + ".json")).write_text(json.dumps(old), encoding="utf-8")
    ref = tmp_path / "reference.json"
    assert ra.run_k03(human_reference=ref, **params)["status"] == "passed"
    state = json.loads(params["state_path"].read_text(encoding="utf-8"))
    state["pages"][old["page_id"]]["status"] = "failed"
    params["state_path"].write_text(json.dumps(state), encoding="utf-8")
    result = ra.run_k02(config_path=tmp_path / "config.json", inventory_path=None, **params)
    assert result["details"]["ocr_covered"] == 47
    assert result["status"] == "pending_human"
    assert ra.run_k03(human_reference=ref, **params)["status"] == "blocked"


def test_k03_self_report_without_ocr_rejected(tmp_path):
    row = dict(reference="甲", hypothesis="甲", figure_correct=1, figure_total=1,
               table_correct=1, table_total=1, key_checks=["false"])
    ref = tmp_path / "reference.json"
    ref.write_text(json.dumps([row]), encoding="utf-8")
    assert ra.run_k03(human_reference=ref, cache_dir=None, out_dir=tmp_path)["status"] == "blocked"
    assert ra.evaluate_k03_records([row])["status"] == "failed"
    row.update(key_checks=[True], figure_correct=2)
    assert ra.evaluate_k03_records([row])["status"] == "blocked"


def test_k03_real_results_ignore_self_reported_counts_and_compare_caption(tmp_path):
    params = _bound_ocr_fixture(tmp_path)
    ref = tmp_path / "reference.json"
    refs = json.loads(ref.read_text(encoding="utf-8"))
    refs[0].update(figures=[{"figure_no": "图1", "caption": "地下室"}], figure_correct=1, figure_total=1)
    ref.write_text(json.dumps(refs), encoding="utf-8")
    assert ra.run_k03(human_reference=ref, **params)["status"] == "failed"
    refs[0].update(key_checks=["false"])
    ref.write_text(json.dumps(refs), encoding="utf-8")
    assert ra.run_k03(human_reference=ref, **params)["status"] == "blocked"
    ref.write_text(json.dumps(refs[1:]), encoding="utf-8")
    assert ra.run_k03(human_reference=ref, **params)["status"] == "blocked"


def test_k02_does_not_trust_self_declared_book_count_or_repeated_page():
    sample = _sample_dict()
    root = sample["roots"]["b01"]
    for row in root["selected"]:
        row["source_id"] = "dst-b01"
        row["page_id"] = page_id(row["source_id"], row["page_no"])
    assert ra.evaluate_k02_sample(sample, _all_ids(sample))["status"] == "failed"
    sample = _sample_dict()
    rows = sample["roots"]["b01"]["selected"]
    rows[0] = rows[1]
    assert ra.evaluate_k02_sample(sample, _all_ids(sample))["status"] == "failed"
