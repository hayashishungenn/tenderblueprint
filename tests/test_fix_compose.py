"""S26 组稿的来源、覆盖和重用输出目录回归。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.distill.compose import (
    ComposeError,
    compile_and_backfill,
    load_source_modules,
    plan_composition,
)
from tests.test_s25_package import _build
from tests.test_s26_compose import (
    EXPECTED_DIR,
    NEEDS_TYPST_DOC,
    _compose_tmp,
    _pdf_info,
    _request,
    _workspace,
)


def test_overwrite_exchanges_complete_tree_and_preserves_manual_backup(tmp_path):
    bright = _request()
    bright["tender"].update(tenderer="OLD-BIDDER")
    _compose_tmp(tmp_path, bright)
    out = tmp_path / "out"
    old = out / "source/main.typ"
    assert "OLD-BIDDER" in old.read_text(encoding="utf-8")
    (out / "manual.txt").write_text("私有原件", encoding="utf-8")
    request = _request(mode="document")
    request["tender"].update(bid_mode="anonymous")
    result = _compose_tmp(tmp_path, request)
    assert old.is_file() and "OLD-BIDDER" not in old.read_text(encoding="utf-8")
    assert (out / "source/chapters").is_dir()
    assert (Path(result["backup_dir"]) / "manual.txt").read_text(encoding="utf-8") == "私有原件"
    assert all(b"OLD-BIDDER" not in p.read_bytes() for p in out.rglob("*") if p.is_file())


@NEEDS_TYPST_DOC
def test_document_dark_compiles_current_entry_even_with_stale_subdir(tmp_path):
    bright = _request()
    bright["tender"].update(tenderer="OLD-BIDDER")
    _compose_tmp(tmp_path, bright)
    request = _request(mode="document")
    request["tender"].update(tenderer="OLD-BIDDER", bid_mode="anonymous")
    result = _compose_tmp(tmp_path, request, compile_pdf=True)
    src = Path(result["source_dir"])
    assert not (src / "document").exists()
    assert "OLD-BIDDER" not in _pdf_info(src / "main.pdf")[3]
    # 外部调用回填时，即便另有同名旧目录，也要以覆盖报告的模式为准。
    stale = src / "document"
    stale.mkdir()
    (stale / "main.typ").write_text("OLD-BIDDER", encoding="utf-8")
    compile_and_backfill(src.parent)
    assert not (stale / "main.pdf").exists()


def test_failed_compile_leaves_last_output(tmp_path, monkeypatch):
    _compose_tmp(tmp_path)
    source = tmp_path / "out/source/main.typ"
    old = source.read_bytes()

    def fail(_path):
        raise ComposeError("compile_failed", "合成失败")

    monkeypatch.setattr("tenderblueprint.distill.compose.compile_project", fail)
    with pytest.raises(ComposeError, match="合成失败"):
        _compose_tmp(tmp_path, _request(mode="document"), compile_pdf=True)
    assert source.read_bytes() == old


def test_unowned_nonempty_directory_is_untouched(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    sentinel = out / "note.txt"
    sentinel.write_text("保留", encoding="utf-8")
    with pytest.raises(ComposeError) as exc:
        _compose_tmp(tmp_path)
    assert exc.value.code == "output_unowned"
    assert list(out.iterdir()) == [sentinel]


def test_modified_release_blocks_composition(tmp_path):
    lib, _ = _build(tmp_path)
    meta = lib / "releases/1.0.0/modules/roof.waterproof/meta.json"
    data = json.loads(meta.read_text(encoding="utf-8"))
    data["requires"] = []
    meta.write_text(json.dumps(data), encoding="utf-8")
    for path in (lib, lib / "current.json", lib / "releases/1.0.0"):
        with pytest.raises(ComposeError) as exc:
            plan_composition(_request(conditions=[]), source=path)
        assert exc.value.code == "package_validation_failed"
        assert "hash_mismatch" in {item["code"] for item in exc.value.details["errors"]}


@pytest.mark.parametrize("source", [
    {"package": EXPECTED_DIR},
    {"path": EXPECTED_DIR, "expected_kind": "private"},
    {"package": EXPECTED_DIR, "expected_kind": "private"},
])
def test_package_request_never_falls_back_to_workspace(source):
    with pytest.raises(ComposeError) as exc:
        load_source_modules(source)
    assert exc.value.code == "package_required"
    with pytest.raises(ComposeError):
        plan_composition(_request(source=source), source=EXPECTED_DIR)
    ws = _workspace()
    with pytest.raises(ComposeError):
        plan_composition(_request(source=source), ws["modules"], ws["texts_by_module"])


def test_required_modules_all_by_default_and_explicit_any(tmp_path):
    req = _request(chapters=[])
    row = req["requirements"][0]
    req["requirements"] = [row]
    row.pop("required_figures")
    row["module_ids"] = ["roof.waterproof", "steel.missing"]
    report = _compose_tmp(tmp_path, req)
    assert report["summary"]["mandatory_responded"] == 0
    assert report["coverage"]["requirements"][0]["status"] == "mandatory_partial"
    assert report["gaps"]["gaps"][0]["needed_materials"] == ["steel.missing"]
    assert report["blocked"] and not report["complete"]
    row["module_match"] = "any"
    # S42：必填参数补齐后才能判 content_ready；module_match=any 不改变待核阻断。
    req["parameters"].update({"thickness_mm": "4", "material_spec": "SBS改性沥青卷材", "rainfall_threshold_mm": "25"})
    assert _compose_tmp(tmp_path, req)["complete"]
    row["module_match"] = "bad"
    with pytest.raises(ComposeError):
        _compose_tmp(tmp_path, req)


def test_concurrent_package_edit_discards_in_memory_result(tmp_path, monkeypatch):
    from tenderblueprint.distill.workspace import load_module_workspace

    lib, _ = _build(tmp_path)

    def changed(root):
        data = load_module_workspace(root)
        body = root / "modules/roof.waterproof/body.md"
        body.write_text(body.read_text(encoding="utf-8") + "合成变化", encoding="utf-8")
        return data

    monkeypatch.setattr("tenderblueprint.distill.compose.load_module_workspace", changed)
    with pytest.raises(ComposeError) as exc:
        load_source_modules(lib)
    assert exc.value.code == "package_changed"


def test_publish_failure_restores_previous_tree(tmp_path, monkeypatch):
    _compose_tmp(tmp_path)
    out = tmp_path / "out"
    old = (out / "internal/coverage.json").read_bytes()
    original_rename = Path.rename

    def fail_install(path, target):
        if path.name == "result" and target == out:
            raise PermissionError("合成发布失败")
        return original_rename(path, target)

    monkeypatch.setattr(Path, "rename", fail_install)
    with pytest.raises(PermissionError):
        _compose_tmp(tmp_path, _request(mode="document"))
    assert (out / "internal/coverage.json").read_bytes() == old
    assert (out / "source/main.typ").is_file()
