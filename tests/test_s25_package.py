"""S25a 自足内容包测试：构建/校验/导入导出/撤销/回退/离线重建。

全部使用 ``examples/distill-roof/expected/`` 合成工作区（7 模块）与临时
目录；不读取真实资料根、不联网。缺陷注入均为合成值（清洗后的假路径、
假来源 ID 与假批注），不得写入真实项目名、人员或路径。
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import tarfile
import zipfile
from pathlib import Path

import pytest

from tenderblueprint.distill.package import (
    PackageError,
    build_release,
    export_release,
    import_release,
    package_gap_report,
    rebuild_catalog,
    revoke_module,
    rollback_release,
    validate_release,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = REPO_ROOT / "examples" / "distill-roof" / "expected"
EXPECTED_MODULES = [
    "finish.protection",
    "quality.defects",
    "quality.defects.local",
    "quality.defects.rework",
    "roof.waterproof",
    "roof.waterproof.coating",
    "seasonal.rainy",
]
CREATED = "2026-12-12T00:00:00Z"


def _copy_workspace(tmp_path: Path, name: str = "ws") -> Path:
    dest = tmp_path / name
    shutil.copytree(WORKSPACE, dest)
    return dest


def _build(tmp_path: Path, version: str = "1.0.0", kind: str = "private", lib_name: str = "lib", workspace=None):
    import uuid

    ws = workspace or _copy_workspace(tmp_path, f"ws-{lib_name}-{version}-{uuid.uuid4().hex[:8]}")
    library = tmp_path / lib_name
    result = build_release(ws, library, version, package_kind=kind, created_at=CREATED)
    return library, result


def _codes(report: dict) -> set[str]:
    return {e["code"] for e in report["errors"]}


def _mutate_meta(ws: Path, module_id: str, mutate) -> Path:
    path = ws / "modules" / module_id / "meta.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    mutate(doc)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _add_asset(ws: Path, rel: str, data: bytes) -> Path:
    path = ws / "assets" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _lib_with_asset(tmp_path: Path, lib_name: str = "lib-asset"):
    ws = _copy_workspace(tmp_path, f"ws-{lib_name}")
    _add_asset(ws, "diagram.svg", b"<svg>synthetic diagram</svg>\n")
    library, _result = _build(tmp_path, lib_name=lib_name, workspace=ws)
    return library, library / "releases" / "1.0.0"


# ---------------------------------------------------------------------------
# 构建契约与确定性
# ---------------------------------------------------------------------------


def test_build_private_release_contract(tmp_path):
    library, result = _build(tmp_path)
    release = library / "releases" / "1.0.0"
    assert result["module_count"] == 7
    assert result["package_kind"] == "private"
    assert result["parent_version"] is None
    for rel in (
        "manifest.json", "catalog.json", "provenance.json", "revocations.json",
        "assets", "reports/build-report.json",
        "modules/roof.waterproof/meta.json",
        "modules/roof.waterproof/body.md",
        "modules/roof.waterproof/visual.json",
    ):
        assert (release / rel).exists(), rel

    manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["format_version"] == "1.0"
    assert manifest["compat_range"] == ">=1.0.0,<2.0.0"
    assert manifest["package_kind"] == "private"
    assert manifest["created_at"] == CREATED
    assert sorted(manifest["modules"]) == EXPECTED_MODULES
    import hashlib

    for mid, entry in manifest["modules"].items():
        for name, field in (("meta.json", "meta_sha256"), ("body.md", "body_sha256"), ("visual.json", "visual_sha256")):
            data = (release / "modules" / mid / name).read_bytes()
            assert hashlib.sha256(data).hexdigest() == entry[field]

    catalog = json.loads((release / "catalog.json").read_text(encoding="utf-8"))
    assert catalog["available_module_ids"] == EXPECTED_MODULES
    assert catalog["revoked_module_ids"] == []
    current = json.loads((library / "current.json").read_text(encoding="utf-8"))
    assert current["package_version"] == "1.0.0"
    assert current["release"] == "releases/1.0.0"

    report = validate_release(release)
    assert report["ok"] is True, report["errors"]
    assert report["available_module_ids"] == EXPECTED_MODULES
    # 经库根 + current.json 也能定位同一发布版
    assert validate_release(library)["package_version"] == "1.0.0"


def test_build_is_deterministic_with_fixed_created_at(tmp_path):
    lib_a, _ = _build(tmp_path, lib_name="lib-a")
    lib_b, _ = _build(tmp_path, lib_name="lib-b")
    for rel in ("manifest.json", "catalog.json", "provenance.json"):
        assert (lib_a / "releases" / "1.0.0" / rel).read_bytes() == (
            lib_b / "releases" / "1.0.0" / rel
        ).read_bytes(), rel


def test_second_build_infers_parent_and_updates_current(tmp_path):
    library, _ = _build(tmp_path, version="1.0.0")
    ws2 = _copy_workspace(tmp_path, "ws-v2")
    result = build_release(ws2, library, "1.1.0", package_kind="private", created_at=CREATED)
    assert result["parent_version"] == "1.0.0"
    current = json.loads((library / "current.json").read_text(encoding="utf-8"))
    assert current["package_version"] == "1.1.0"
    assert current["previous_version"] == "1.0.0"


def test_build_failure_retains_old_version_and_current(tmp_path):
    library, _ = _build(tmp_path, version="1.0.0")
    ws_bad = _copy_workspace(tmp_path, "ws-bad")
    body = ws_bad / "modules" / "roof.waterproof" / "body.md"
    text = body.read_text(encoding="utf-8").replace("<!-- tb:block b01 -->", "块标记被删", 1)
    body.write_text(text, encoding="utf-8")
    with pytest.raises(PackageError) as caught:
        build_release(ws_bad, library, "1.1.0", package_kind="private", created_at=CREATED)
    assert caught.value.code == "build_validation_failed"
    assert not (library / "releases" / "1.1.0").exists()
    assert [p.name for p in library.iterdir() if p.name.startswith(".build-")] == []
    current = json.loads((library / "current.json").read_text(encoding="utf-8"))
    assert current["package_version"] == "1.0.0"
    assert validate_release(library / "releases" / "1.0.0")["ok"] is True


def test_release_exists_refused_and_old_kept(tmp_path):
    library, _ = _build(tmp_path, version="1.0.0")
    manifest_before = (library / "releases" / "1.0.0" / "manifest.json").read_bytes()
    with pytest.raises(PackageError) as caught:
        _build(tmp_path, version="1.0.0", lib_name="lib")
    assert caught.value.code == "release_exists"
    assert (library / "releases" / "1.0.0" / "manifest.json").read_bytes() == manifest_before


def test_workspace_catalog_mismatch_rejected(tmp_path):
    ws = _copy_workspace(tmp_path)
    catalog_path = ws / "catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    catalog["modules"] = catalog["modules"][:-1]
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with pytest.raises(PackageError) as caught:
        build_release(ws, tmp_path / "lib", "1.0.0", package_kind="private", created_at=CREATED)
    assert caught.value.code == "catalog_mismatch"
    assert not (tmp_path / "lib" / "releases" / "1.0.0").exists()


# ---------------------------------------------------------------------------
# 公开合成包隔离（D10 的公开侧）
# ---------------------------------------------------------------------------


def test_public_synthetic_builds_from_expected(tmp_path):
    library, result = _build(tmp_path, kind="public_synthetic", lib_name="lib-pub")
    assert result["package_kind"] == "public_synthetic"
    report = validate_release(library / "releases" / "1.0.0")
    assert report["ok"] is True, report["errors"]
    assert report["assets"] == {}


def test_public_rejects_private_source_id(tmp_path):
    ws = _copy_workspace(tmp_path)

    def plant(doc):
        doc["blocks"][0]["sources"][0]["source_id"] = "priv-合成项目-01"

    _mutate_meta(ws, "roof.waterproof", plant)
    with pytest.raises(PackageError) as caught:
        build_release(ws, tmp_path / "lib-pub", "1.0.0", package_kind="public_synthetic", created_at=CREATED)
    assert caught.value.code == "build_validation_failed"
    details = json.dumps(caught.value.details, ensure_ascii=False)
    assert "public_private_source_id" in details
    assert not (tmp_path / "lib-pub" / "releases" / "1.0.0").exists()
    # 同一工作区作为私有包仍可构建（隔离只约束公开包）
    assert build_release(ws, tmp_path / "lib-priv", "1.0.0", package_kind="private", created_at=CREATED)["ok"]


def test_public_rejects_absolute_path_in_body(tmp_path):
    ws = _copy_workspace(tmp_path)
    body = ws / "modules" / "seasonal.rainy" / "body.md"
    body.write_text(
        body.read_text(encoding="utf-8") + "\n来源：C:\\Users\\tester\\private\\记录.md\n",
        encoding="utf-8",
    )
    with pytest.raises(PackageError) as caught:
        build_release(ws, tmp_path / "lib-pub", "1.0.0", package_kind="public_synthetic", created_at=CREATED)
    assert "abs_path_forbidden" in json.dumps(caught.value.details, ensure_ascii=False)


def test_public_rejects_private_note_and_asset(tmp_path):
    ws = _copy_workspace(tmp_path)
    _mutate_meta(ws, "finish.protection", lambda doc: doc["review"].update({"note": "私有批注：合成复核记录"}))
    with pytest.raises(PackageError) as caught:
        build_release(ws, tmp_path / "lib-pub", "1.0.0", package_kind="public_synthetic", created_at=CREATED)
    assert "public_private_marker" in json.dumps(caught.value.details, ensure_ascii=False)

    ws2 = _copy_workspace(tmp_path, "ws-asset")
    _add_asset(ws2, "private-note.txt", b"synthetic note bytes\n")
    with pytest.raises(PackageError) as caught2:
        build_release(ws2, tmp_path / "lib-pub2", "1.0.0", package_kind="public_synthetic", created_at=CREATED)
    assert "public_asset_forbidden" in json.dumps(caught2.value.details, ensure_ascii=False)
    # 私有包允许随包资产
    result = build_release(ws2, tmp_path / "lib-priv2", "1.0.0", package_kind="private", created_at=CREATED)
    assert result["asset_count"] == 1


def test_build_rejects_executable_asset_and_external_image(tmp_path):
    ws = _copy_workspace(tmp_path)
    _add_asset(ws, "run.ps1", b"Write-Host synthetic\n")
    with pytest.raises(PackageError) as caught:
        build_release(ws, tmp_path / "lib", "1.0.0", package_kind="private", created_at=CREATED)
    assert "asset_forbidden" in json.dumps(caught.value.details, ensure_ascii=False)

    ws2 = _copy_workspace(tmp_path, "ws-ext")
    body = ws2 / "modules" / "roof.waterproof" / "body.md"
    body.write_text(
        body.read_text(encoding="utf-8") + "\n![示意](https://example.invalid/chart.png)\n",
        encoding="utf-8",
    )
    with pytest.raises(PackageError) as caught2:
        build_release(ws2, tmp_path / "lib2", "1.0.0", package_kind="private", created_at=CREATED)
    assert "external_reference" in json.dumps(caught2.value.details, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 校验：损坏/缺失逐项报错（D04）
# ---------------------------------------------------------------------------


def test_validate_missing_path_reports_not_raises(tmp_path):
    report = validate_release(tmp_path / "不存在的库")
    assert report["ok"] is False
    assert "path_missing" in _codes(report)


def test_validate_detects_body_tamper(tmp_path):
    library, _ = _build(tmp_path)
    body = library / "releases" / "1.0.0" / "modules" / "roof.waterproof" / "body.md"
    body.write_text(body.read_text(encoding="utf-8") + "\n被篡改的一句合成文本。\n", encoding="utf-8")
    report = validate_release(library / "releases" / "1.0.0")
    assert report["ok"] is False
    assert "hash_mismatch" in _codes(report)


def test_validate_detects_asset_damage_and_missing(tmp_path):
    _library, release = _lib_with_asset(tmp_path, "lib-damage")
    asset = release / "assets" / "diagram.svg"
    original = asset.read_bytes()

    asset.write_bytes(original + b"tampered")
    report = validate_release(release)
    assert report["ok"] is False
    assert "asset_hash_mismatch" in _codes(report)

    asset.write_bytes(original)
    assert validate_release(release)["ok"] is True
    asset.unlink()
    report = validate_release(release)
    assert report["ok"] is False
    assert "asset_missing" in _codes(report)


def test_validate_detects_missing_module_file_and_unlisted_asset(tmp_path):
    _library, release = _lib_with_asset(tmp_path, "lib-missing")
    (release / "modules" / "seasonal.rainy" / "visual.json").unlink()
    (release / "assets" / "extra.txt").write_text("未登记合成资产\n", encoding="utf-8")
    report = validate_release(release)
    assert report["ok"] is False
    assert {"module_file_missing", "asset_unlisted"} <= _codes(report)


def test_validate_detects_external_reference_tamper(tmp_path):
    library, _ = _build(tmp_path)
    body = library / "releases" / "1.0.0" / "modules" / "seasonal.rainy" / "body.md"
    body.write_text(
        body.read_text(encoding="utf-8") + "\n![图](https://example.invalid/x.png)\n",
        encoding="utf-8",
    )
    report = validate_release(library / "releases" / "1.0.0")
    assert report["ok"] is False
    assert "external_reference" in _codes(report)


def test_validate_rejects_symlink_when_creatable(tmp_path):
    library, _ = _build(tmp_path)
    release = library / "releases" / "1.0.0"
    link = release / "modules" / "roof.waterproof" / "linked-body.md"
    target = release / "modules" / "roof.waterproof" / "body.md"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("当前环境无权创建符号链接")
    report = validate_release(release)
    assert report["ok"] is False
    assert "symlink_forbidden" in _codes(report)


# ---------------------------------------------------------------------------
# 导出 / 导入（含归档防护）
# ---------------------------------------------------------------------------


def test_export_import_directory_and_zip_roundtrip(tmp_path):
    library, _ = _build(tmp_path)
    release = library / "releases" / "1.0.0"

    exported_dir = tmp_path / "exported-dir"
    result = export_release(release, exported_dir)
    assert result["format"] == "directory"
    assert (exported_dir / "manifest.json").is_file()
    with pytest.raises(PackageError) as caught:
        export_release(release, exported_dir)
    assert caught.value.code == "export_exists"

    imported = import_release(exported_dir, tmp_path / "lib-imported")
    assert imported["package_version"] == "1.0.0"
    assert validate_release(tmp_path / "lib-imported" / "releases" / "1.0.0")["ok"] is True
    # 导入不移动目标库的当前指针
    assert not (tmp_path / "lib-imported" / "current.json").exists()

    archive = tmp_path / "release.zip"
    zip_result = export_release(release, archive)
    assert zip_result["format"] == "zip"
    assert zip_result["archive_sha256"]
    import_release(archive, tmp_path / "lib-zip")
    report = validate_release(tmp_path / "lib-zip" / "releases" / "1.0.0")
    assert report["ok"] is True, report["errors"]

    tar_archive = tmp_path / "release.tar.gz"
    tar_result = export_release(release, tar_archive)
    assert tar_result["format"] == "tar"
    import_release(tar_archive, tmp_path / "lib-tar")
    assert validate_release(tmp_path / "lib-tar" / "releases" / "1.0.0")["ok"] is True


def test_import_rejects_duplicate_version(tmp_path):
    library, _ = _build(tmp_path)
    archive = tmp_path / "release.zip"
    export_release(library / "releases" / "1.0.0", archive)
    import_release(archive, tmp_path / "lib-once")
    with pytest.raises(PackageError) as caught:
        import_release(archive, tmp_path / "lib-once")
    assert caught.value.code == "release_exists"


def test_import_rejects_tampered_package(tmp_path):
    library, _ = _build(tmp_path)
    tampered = tmp_path / "tampered"
    shutil.copytree(library / "releases" / "1.0.0", tampered)
    body = tampered / "modules" / "roof.waterproof" / "body.md"
    body.write_text(body.read_text(encoding="utf-8") + "\n篡改合成句。\n", encoding="utf-8")
    with pytest.raises(PackageError) as caught:
        import_release(tampered, tmp_path / "lib-tampered")
    assert caught.value.code == "import_validation_failed"
    assert not (tmp_path / "lib-tampered" / "releases" / "1.0.0").exists()


def test_import_kind_mismatch_refused(tmp_path):
    _library, _result = _build(tmp_path, kind="public_synthetic", lib_name="lib-pub")
    archive = tmp_path / "public.zip"
    export_release(tmp_path / "lib-pub" / "releases" / "1.0.0", archive)
    with pytest.raises(PackageError) as caught:
        import_release(archive, tmp_path / "lib-strict", expected_kind="private")
    assert caught.value.code == "kind_mismatch"


def _write_zip_with_member(archive: Path, arcname: str, data: bytes, *, symlink: bool = False) -> None:
    with zipfile.ZipFile(archive, "w") as zf:
        info = zipfile.ZipInfo(arcname)
        if symlink:
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, data)


def test_import_rejects_traversal_symlink_and_oversize(tmp_path):
    traversal = tmp_path / "evil.zip"
    _write_zip_with_member(traversal, "../evil.txt", b"synthetic evil\n")
    with pytest.raises(PackageError) as caught:
        import_release(traversal, tmp_path / "lib-evil")
    assert caught.value.code == "archive_path_unsafe"
    assert not (tmp_path / "evil.txt").exists()
    assert not (tmp_path / "lib-evil" / "releases").exists()

    linked = tmp_path / "linked.zip"
    _write_zip_with_member(linked, "modules/link", b"synthetic target", symlink=True)
    with pytest.raises(PackageError) as caught2:
        import_release(linked, tmp_path / "lib-linked")
    assert caught2.value.code == "archive_symlink_forbidden"

    library, _ = _build(tmp_path, lib_name="lib-src")
    good = tmp_path / "good.zip"
    export_release(library / "releases" / "1.0.0", good)
    with pytest.raises(PackageError) as caught3:
        import_release(good, tmp_path / "lib-small", max_total_bytes=64)
    assert caught3.value.code == "archive_too_large"
    with pytest.raises(PackageError) as caught4:
        import_release(good, tmp_path / "lib-small2", max_members=2)
    assert caught4.value.code == "archive_too_many_members"
    with pytest.raises(PackageError) as caught5:
        import_release(good, tmp_path / "lib-small3", max_member_bytes=16)
    assert caught5.value.code == "archive_member_too_large"


def test_import_rejects_tar_symlink_and_traversal(tmp_path):
    linked = tmp_path / "linked.tar.gz"
    with tarfile.open(linked, "w:gz") as tf:
        info = tarfile.TarInfo("modules/link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tf.addfile(info)
    with pytest.raises(PackageError) as caught:
        import_release(linked, tmp_path / "lib-tarlink")
    assert caught.value.code == "archive_symlink_forbidden"

    traversal = tmp_path / "evil.tar.gz"
    with tarfile.open(traversal, "w:gz") as tf:
        info = tarfile.TarInfo("../evil.txt")
        data = b"synthetic evil\n"
        info.size = len(data)
        tf.addfile(info, __import__("io").BytesIO(data))
    with pytest.raises(PackageError) as caught2:
        import_release(traversal, tmp_path / "lib-tarevil")
    assert caught2.value.code == "archive_path_unsafe"
    assert not (tmp_path / "evil.txt").exists()


# ---------------------------------------------------------------------------
# 撤销、依赖报告与回退（D03/D04）
# ---------------------------------------------------------------------------


def test_revoke_module_quarantines_and_reports_dependents(tmp_path):
    library, _ = _build(tmp_path)
    projects = [
        {
            "project_id": "synthetic-project-a",
            "locked_package_version": "1.0.0",
            "modules": ["roof.waterproof"],
        },
        {
            "project_id": "synthetic-project-b",
            "locked_package_version": "1.0.0",
            "modules": ["seasonal.rainy"],
        },
    ]
    result = revoke_module(
        library, "roof.waterproof", "合成来源授权撤销，隔离主干模块",
        projects=projects, revoked_at=CREATED,
    )
    assert result["ok"] is True
    assert result["already_revoked"] is False
    affected = {item["module_id"]: item["relation"] for item in result["affected_modules"]}
    assert affected.get("roof.waterproof.coating") == "branch_of"
    proj_ids = {p["project_id"] for p in result["affected_projects"]}
    assert proj_ids == {"synthetic-project-a"}
    assert "roof.waterproof" not in result["available_module_ids"]
    assert "seasonal.rainy" in result["available_module_ids"]

    release = library / "releases" / "1.0.0"
    catalog = json.loads((release / "catalog.json").read_text(encoding="utf-8"))
    assert "roof.waterproof" not in catalog["available_module_ids"]
    assert catalog["revoked_module_ids"] == ["roof.waterproof"]
    records = json.loads((library / "revocations.json").read_text(encoding="utf-8"))["revocations"]
    assert [r["module_id"] for r in records] == ["roof.waterproof"]
    assert records[0]["reason"] == "合成来源授权撤销，隔离主干模块"
    assert (release / "reports" / "revocation-roof.waterproof.json").is_file()
    # 模块正文仍在包内但退出可用目录；包整体校验仍通过（隔离而非损坏）
    assert (release / "modules" / "roof.waterproof" / "body.md").is_file()
    assert validate_release(release)["ok"] is True
    rebuilt = rebuild_catalog(release)
    assert "roof.waterproof" not in rebuilt["available_module_ids"]
    assert "roof.waterproof" not in rebuilt["search_index"]
    assert rebuilt["revoked_module_ids"] == ["roof.waterproof"]


def test_revoke_is_idempotent_and_validates_input(tmp_path):
    library, _ = _build(tmp_path)
    first = revoke_module(library / "releases" / "1.0.0", "seasonal.rainy", "合成季节模块来源撤销", revoked_at=CREATED)
    second = revoke_module(library / "releases" / "1.0.0", "seasonal.rainy", "重复登记应幂等", revoked_at="2026-12-13T00:00:00Z")
    assert first["already_revoked"] is False
    assert second["already_revoked"] is True
    assert second["revoked_at"] == CREATED
    records = json.loads((library / "revocations.json").read_text(encoding="utf-8"))["revocations"]
    assert len(records) == 1

    with pytest.raises(PackageError) as caught:
        revoke_module(library, "不存在的模块", "合成原因")
    assert caught.value.code == "module_not_found"
    with pytest.raises(PackageError) as caught2:
        revoke_module(library, "seasonal.rainy", "  ")
    assert caught2.value.code == "revocation_reason_required"


def test_rollback_applies_revocations_and_preserves_locks(tmp_path):
    library, _ = _build(tmp_path, version="1.0.0")
    ws2 = _copy_workspace(tmp_path, "ws-v11")
    build_release(ws2, library, "1.1.0", package_kind="private", created_at=CREATED)

    # 旧项目锁定字段写入 current.json（模板版本 + 项目锁定列表）
    current_path = library / "current.json"
    current = json.loads(current_path.read_text(encoding="utf-8"))
    current["template_lock"] = {"template_version": "synthetic-template-1"}
    current["locked_projects"] = [{"project_id": "synthetic-project-a", "locked_package_version": "1.0.0"}]
    current_path.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    revoke_module(library, "seasonal.rainy", "合成雨季来源撤销", revoked_at=CREATED)
    result = rollback_release(library, "1.0.0")

    assert result["rolled_back"] is True
    assert result["from_version"] == "1.1.0"
    assert "seasonal.rainy" in result["applied_revocations"]
    assert "seasonal.rainy" not in result["available_module_ids"]
    assert "template_lock" in result["preserved_keys"]

    current_after = json.loads(current_path.read_text(encoding="utf-8"))
    assert current_after["package_version"] == "1.0.0"
    assert current_after["rolled_back_from"] == "1.1.0"
    assert current_after["template_lock"] == {"template_version": "synthetic-template-1"}
    assert current_after["locked_projects"][0]["project_id"] == "synthetic-project-a"

    # 回退不能重新启用已撤销模块：目标版目录与校验结论一致
    release_v1 = library / "releases" / "1.0.0"
    assert validate_release(release_v1)["ok"] is True
    rebuilt = rebuild_catalog(release_v1)
    assert "seasonal.rainy" not in rebuilt["available_module_ids"]
    assert "seasonal.rainy" not in rebuilt["search_index"]


def test_rollback_missing_target_keeps_pointer(tmp_path):
    library, _ = _build(tmp_path, version="1.0.0")
    with pytest.raises(PackageError) as caught:
        rollback_release(library / "current.json", "9.9.9")
    assert caught.value.code == "release_not_found"
    current = json.loads((library / "current.json").read_text(encoding="utf-8"))
    assert current["package_version"] == "1.0.0"


def test_import_applies_existing_library_revocations(tmp_path):
    source_lib, _ = _build(tmp_path, version="2.0.0", lib_name="lib-src2")
    archive = tmp_path / "v2.zip"
    export_release(source_lib / "releases" / "2.0.0", archive)

    dest_lib, _ = _build(tmp_path, version="1.0.0", lib_name="lib-dest2")
    revoke_module(dest_lib, "seasonal.rainy", "合成来源撤销（导入前登记）", revoked_at=CREATED)

    result = import_release(archive, dest_lib)
    assert result["applied_revocations"] == ["seasonal.rainy"]
    report = validate_release(dest_lib / "releases" / "2.0.0")
    assert report["ok"] is True, report["errors"]
    assert "seasonal.rainy" not in report["available_module_ids"]


# ---------------------------------------------------------------------------
# 离线重建与私有包缺口（D10）
# ---------------------------------------------------------------------------


def test_rebuild_catalog_after_hiding_workspace(tmp_path):
    ws = _copy_workspace(tmp_path, "ws-hidden")
    library, _ = _build(tmp_path, workspace=ws)
    release = library / "releases" / "1.0.0"
    original_catalog = json.loads((WORKSPACE / "catalog.json").read_text(encoding="utf-8"))

    # 隐藏原工作区后仅凭包重建，不读原始资料根
    hidden = tmp_path / "ws-hidden-away"
    ws.rename(hidden)
    rebuilt = rebuild_catalog(release)
    assert [e["module_id"] for e in rebuilt["modules"]] == EXPECTED_MODULES
    by_id = {e["module_id"]: e for e in rebuilt["modules"]}
    for entry in original_catalog["modules"]:
        assert by_id[entry["module_id"]]["topics"] == entry["topics"]
        assert by_id[entry["module_id"]]["block_count"] == entry["block_count"]
    assert set(rebuilt["search_index"]) == set(EXPECTED_MODULES)
    assert "屋面" in rebuilt["search_index"]["roof.waterproof"]["terms"]
    assert "zone" in rebuilt["search_index"]["roof.waterproof"]["parameter_keys"]

    # write=True 同步目录与 manifest 哈希后仍可校验
    rebuild_catalog(release, write=True)
    assert validate_release(release)["ok"] is True


def test_rebuild_catalog_rejects_corrupt_package(tmp_path):
    library, _ = _build(tmp_path)
    release = library / "releases" / "1.0.0"
    visual = release / "modules" / "roof.waterproof" / "visual.json"
    doc = json.loads(visual.read_text(encoding="utf-8"))
    doc["blocks"] = doc["blocks"][:-1]
    visual.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with pytest.raises(PackageError) as caught:
        rebuild_catalog(release)
    assert caught.value.code == "catalog_rebuild_failed"


def test_package_gap_report_missing_private_not_filled_by_public(tmp_path):
    public_lib, _ = _build(tmp_path, kind="public_synthetic", lib_name="lib-only-public")
    gap = package_gap_report(public_lib, "private")
    assert gap["ok"] is False
    assert gap["available_module_ids"] == []
    assert "public_sample_not_substitute" in {g["code"] for g in gap["gaps"]}

    missing = package_gap_report(tmp_path / "没有私有库", "private")
    assert missing["ok"] is False
    assert missing["available_module_ids"] == []
    assert "private_package_missing" in {g["code"] for g in missing["gaps"]}

    private_lib, _ = _build(tmp_path, lib_name="lib-real-private")
    found = package_gap_report(private_lib, "private")
    assert found["ok"] is True, found["gaps"]
    assert found["available_module_ids"] == EXPECTED_MODULES

