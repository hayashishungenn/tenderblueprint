"""R09、R10：异常撤销记录与非法回退目标必须保持库内容不变。"""

import json
import shutil
from pathlib import Path

import pytest

from tenderblueprint.distill import package as pkg


@pytest.fixture
def library(tmp_path):
    source = Path(__file__).resolve().parents[1] / "examples" / "distill-roof" / "expected"
    root = tmp_path / "library"
    for version in ("1.0.0", "2.0.0"):
        pkg.build_release(source, root, version, package_kind="private")
    pkg.revoke_module(root, "roof.waterproof", "合成来源失效")
    return root


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("bad", ["{", "[]", "{}", '{"format_version":"1.0","revocations":[{}]}'])
def test_bad_ledger_blocks_rebuild_validation_and_rollback(library, bad):
    (library / "revocations.json").write_text(bad, encoding="utf-8")
    before = snapshot(library)
    report = pkg.validate_release(library)
    assert not report["ok"] and not report["available_module_ids"]
    assert "revocation_invalid" in {e["code"] for e in report["errors"]}
    with pytest.raises(pkg.PackageError):
        pkg.rebuild_catalog(library)
    with pytest.raises(pkg.PackageError) as err:
        pkg.rollback_release(library, "1.0.0")
    assert err.value.code == "revocation_invalid"
    assert snapshot(library) == before


def test_missing_ledger_cannot_resurrect_current_revocations(library):
    (library / "revocations.json").rename(library / "saved.json")
    before = snapshot(library)
    with pytest.raises(pkg.PackageError) as err:
        pkg.rollback_release(library, "1.0.0")
    assert err.value.code == "revocation_invalid"
    assert snapshot(library) == before


def test_outside_or_invalid_target_is_untouched(library):
    unrelated = library / "unrelated"
    unrelated.mkdir()
    before = snapshot(library)
    for version in ("../unrelated", r"..\unrelated", str(unrelated), "1.0.0/.", ".", "1.0.0+test."):
        with pytest.raises(pkg.PackageError) as err:
            pkg.rollback_release(library, version)
        assert err.value.code == "version_invalid"
    assert snapshot(library) == before


def test_target_link_rejected(library, monkeypatch):
    target = library / "releases" / "1.0.0"
    real_is_link = pkg._is_link
    monkeypatch.setattr(pkg, "_is_link", lambda path: path == target or real_is_link(path))
    before = snapshot(library)
    with pytest.raises(pkg.PackageError) as err:
        pkg.rollback_release(library, "1.0.0")
    assert err.value.code == "symlink_forbidden"
    assert snapshot(library) == before


@pytest.mark.parametrize("version", ["1.0.0", "2.0.0"])
def test_catalog_corruption_checked_before_rewriting_hashes(library, version):
    path = library / "releases" / version / "catalog.json"
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog["available_module_ids"] = ["stale"]
    path.write_text(json.dumps(catalog), encoding="utf-8")
    before = snapshot(library)
    with pytest.raises(pkg.PackageError) as err:
        pkg.rollback_release(library, version)
    assert err.value.code == "rollback_validation_failed"
    assert snapshot(library) == before


def test_manifest_version_must_match_target_directory(library):
    src = library / "releases" / "1.0.0"
    shutil.copytree(src, src.with_name("3.0.0"))
    before = snapshot(library)
    with pytest.raises(pkg.PackageError) as err:
        pkg.rollback_release(library, "3.0.0")
    assert err.value.code == "rollback_validation_failed"
    assert snapshot(library) == before


def test_failed_pointer_write_restores_target_snapshot(library, monkeypatch):
    before = snapshot(library)
    write = pkg._atomic_write_json

    def failed_write(path, doc):
        if path == library / "current.json":
            raise OSError("指针写入失败")
        write(path, doc)

    monkeypatch.setattr(pkg, "_atomic_write_json", failed_write)
    with pytest.raises(OSError, match="指针写入失败"):
        pkg.rollback_release(library, "1.0.0")
    assert snapshot(library) == before
