"""S60.3 DWG 转换与安全 ZIP 解包接入测试。

覆盖：DWG mock 转换成功（DXF 索引 + SHA 缓存 + measurement_allowed=false）、
无转换器显式登记；ZIP 正常中英文解包并追溯、GBK 名还原、Zip-Slip 阻断、
Zip-Bomb 超限阻断、嵌套 ZIP 只登记、未开开关不解包。
全部合成数据，不涉真实项目。
"""

from __future__ import annotations

import hashlib
import json
import textwrap
import zipfile
from pathlib import Path

import pytest

from tenderblueprint.ingest.archive import inspect_zip_archive, unpack_zip_archives
from tenderblueprint.ingest.drawings import extract_drawings
from tenderblueprint.ingest.indexer import index_inputs
from tenderblueprint.workflow.state import init_project


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_project(tmp_path: Path, name: str = "S60 测试") -> Path:
    project = tmp_path / "proj"
    init_project(project, name=name)
    return project


def _write_fake_dwg2dxf(tmp_path: Path) -> Path:
    script = textwrap.dedent(
        """
        import sys
        def main(argv):
            if "--version" in argv:
                print("dwg2dxf 0.15-fake")
                return 0
            out = argv[argv.index("-o") + 1]
            import ezdxf
            doc = ezdxf.new("R2010", setup=True)
            doc.header["$INSUNITS"] = 4
            names = [layer.dxf.name for layer in doc.layers]
            if "A-WALL" not in names:
                doc.layers.add("A-WALL")
            doc.modelspace().add_line((0, 0), (10, 20), dxfattribs={"layer": "A-WALL"})
            doc.saveas(out)
            return 0
        sys.exit(main(sys.argv[1:]))
        """
    )
    path = tmp_path / "fake_dwg2dxf.py"
    path.write_text(script, encoding="utf-8")
    return path


def _index_project(project: Path, **kwargs) -> dict:
    return index_inputs(project, **kwargs)


def _load_sources(project: Path) -> list[dict]:
    data = json.loads((project / "data" / "sources.json").read_text(encoding="utf-8"))
    return data if isinstance(data, list) else data.get("items", [])


# ---------------------------------------------------------------------------
# DWG 转换
# ---------------------------------------------------------------------------


def test_dwg_mock_conversion_indexes_and_caches(tmp_path) -> None:
    project = _make_project(tmp_path)
    dwg = project / "input" / "plan.dwg"
    dwg.parent.mkdir(parents=True, exist_ok=True)
    dwg.write_bytes(b"SYNTHETIC-DWG-DUMMY")
    fake = _write_fake_dwg2dxf(tmp_path)

    summary = index_inputs(project)
    assert any(s["type"] == "dwg" for s in summary["sources"])

    report = extract_drawings(
        project, convert_dwg=True, dwg_converter=fake
    )
    assert report["summary"]["dwg_converted"] == 1
    assert report["summary"]["dwg_conversion_unavailable"] == 0
    assert report["summary"]["entities"] >= 1

    detail = report["sources"][0]
    assert detail["converted_from_source_id"] == detail["source_id"]
    assert detail["measurement_allowed"] is False
    assert detail["scale"]["measurement_allowed"] is False
    assert detail["scale"]["status"] == "unverified"

    # SHA 缓存：产物在 analysis/converted/dwg/<sha16>/，二次运行复用
    cache_dir = project / "analysis" / "converted" / "dwg" / _sha256(dwg)[:16]
    assert (cache_dir / "plan.dxf").is_file()
    report2 = extract_drawings(project, convert_dwg=True, dwg_converter=fake)
    assert report2["summary"]["dwg_converted"] == 1
    assert report2["summary"]["entities"] >= 1


def test_dwg_no_converter_records_unavailable(tmp_path, monkeypatch) -> None:
    project = _make_project(tmp_path)
    dwg = project / "input" / "plan.dwg"
    dwg.parent.mkdir(parents=True, exist_ok=True)
    dwg.write_bytes(b"SYNTHETIC-DWG-DUMMY")
    index_inputs(project)

    # PATH 中无 dwg2dxf 且未指定转换器路径 -> dwg_conversion_unavailable
    monkeypatch.setattr(
        "tenderblueprint.interchange.dwg_adapter.shutil.which",
        lambda name: None,
    )
    report = extract_drawings(project, convert_dwg=True)
    assert report["summary"]["dwg_conversion_unavailable"] == 1
    codes = [e["code"] for e in report["errors"]]
    assert "dwg_conversion_unavailable" in codes


def test_dwg_without_convert_flag_ignored(tmp_path) -> None:
    project = _make_project(tmp_path)
    dwg = project / "input" / "plan.dwg"
    dwg.parent.mkdir(parents=True, exist_ok=True)
    dwg.write_bytes(b"SYNTHETIC-DWG-DUMMY")
    index_inputs(project)
    report = extract_drawings(project)
    assert report["summary"]["sources"] == 0
    assert report["summary"].get("dwg_converted", 0) == 0


# ---------------------------------------------------------------------------
# ZIP 解包
# ---------------------------------------------------------------------------


def _write_zip(path: Path, members: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def test_zip_normal_unpack_and_traceability(tmp_path) -> None:
    project = _make_project(tmp_path)
    _write_zip(
        project / "input" / "pack.zip",
        {
            "说明.txt": "中文说明内容".encode("utf-8"),
            "data/info.txt": b"member info",
        },
    )
    summary = index_inputs(project, unpack_zip=True)
    assert summary["zip_unpacked"] is not None
    assert summary["zip_unpacked"]["unpacked_files"] == 2

    sources = _load_sources(project)
    derived = [s for s in sources if s.get("origin") == "unpacked_zip"]
    assert len(derived) == 2
    members = {s["archive_member"] for s in derived}
    assert "说明.txt" in members
    # 派生成员正常管线：txt 文本层可读
    txt_sources = [s for s in derived if s["type"] == "txt"]
    assert txt_sources
    index = json.loads((project / "analysis" / "index.json").read_text(encoding="utf-8"))
    assert any(e.get("origin") == "unpacked_zip" for e in index["sources"])


def test_zip_without_flag_not_unpacked(tmp_path) -> None:
    project = _make_project(tmp_path)
    _write_zip(project / "input" / "pack.zip", {"a.txt": b"hello"})
    summary = index_inputs(project)
    assert summary.get("zip_unpacked") is None
    assert not (project / "analysis" / "unpacked" / "archive-report.json").exists()
    # zip 本身登记为 zip 类型 unsupported
    sources = _load_sources(project)
    assert any(s["type"] == "zip" for s in sources)


def test_zip_gbk_filename_recoded(tmp_path) -> None:
    project = _make_project(tmp_path)
    zip_path = project / "input" / "gbk.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    # 以 GBK 字节写成员名且不置 UTF-8 flag，模拟旧 Windows 压缩包
    gbk_name_bytes = "中文文件.txt".encode("gbk")
    with zipfile.ZipFile(zip_path, "w") as zf:
        info = zipfile.ZipInfo(filename=gbk_name_bytes.decode("cp437"))
        info.flag_bits = 0
        zf.writestr(info, b"gbk member")
    summary = index_inputs(project, unpack_zip=True)
    assert summary["zip_unpacked"]["unpacked_files"] == 1
    sources = _load_sources(project)
    derived = [s for s in sources if s.get("origin") == "unpacked_zip"]
    assert derived and derived[0]["archive_member"] == "中文文件.txt"


def test_zip_slip_blocked(tmp_path) -> None:
    project = _make_project(tmp_path)
    zip_path = project / "input" / "evil.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("../evil.txt", b"evil")
        zf.writestr("ok.txt", b"ok")
    summary = index_inputs(project, unpack_zip=True)
    report = json.loads(
        (project / "analysis" / "unpacked" / "archive-report.json").read_text(encoding="utf-8")
    )
    codes = [b["code"] for b in report["blocked_entries"]]
    assert "archive_path_unsafe" in codes
    # 穿越文件不得写出项目
    assert not (project.parent / "evil.txt").exists()
    assert not (tmp_path / "evil.txt").exists()


def test_zip_bomb_blocked_by_ratio(tmp_path) -> None:
    project = _make_project(tmp_path)
    zip_path = project / "input" / "bomb.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    # 大量重复零字节 -> 极高压缩比，触发声明压缩比守卫
    payload = b"\x00" * (2 * 1024 * 1024)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.bin", payload)
    summary = index_inputs(project, unpack_zip=True)
    report = json.loads(
        (project / "analysis" / "unpacked" / "archive-report.json").read_text(encoding="utf-8")
    )
    codes = [b["code"] for b in report["blocked_entries"]]
    assert "archive_bomb_suspected" in codes


def test_zip_nested_only_registered(tmp_path) -> None:
    project = _make_project(tmp_path)
    inner = tmp_path / "inner-src.zip"
    _write_zip(inner, {"inner.txt": b"inner"})
    outer = project / "input" / "outer.zip"
    outer.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(outer, "w") as zf:
        zf.writestr("inner.zip", inner.read_bytes())
        zf.writestr("top.txt", b"top")
    summary = index_inputs(project, unpack_zip=True)
    report = json.loads(
        (project / "analysis" / "unpacked" / "archive-report.json").read_text(encoding="utf-8")
    )
    all_nested = [
        n["member"] for a in report["archives"] for n in a.get("nested_archives", [])
    ]
    assert "inner.zip" in all_nested
    # 嵌套成员不得被展开为文件
    all_unpacked = [u["member"] for a in report["archives"] for u in a["unpacked"]]
    assert "inner.zip" not in all_unpacked
    assert "top.txt" in all_unpacked


# --- S63 父包关联与撤回失效 ---------------------------------------------------


def test_zip_same_name_different_content_not_cross_wired(tmp_path) -> None:
    """S63：A/图纸.zip 与 B/图纸.zip 同名异内容，派生成员须分别绑定各自父包。"""
    project = _make_project(tmp_path)
    _write_zip(project / "input" / "A" / "图纸.zip", {"图纸.txt": "A标段".encode("utf-8")})
    _write_zip(project / "input" / "B" / "图纸.zip", {"图纸.txt": "B标段".encode("utf-8")})
    index_inputs(project, unpack_zip=True)
    derived = [s for s in _load_sources(project) if s.get("origin") == "unpacked_zip"]
    assert len(derived) == 2
    by_parent = {s["parent_path"]: s for s in derived}
    assert set(by_parent) == {"input/A/图纸.zip", "input/B/图纸.zip"}
    assert by_parent["input/A/图纸.zip"]["parent_sha256"]
    assert by_parent["input/B/图纸.zip"]["parent_sha256"]
    assert by_parent["input/A/图纸.zip"]["parent_sha256"] != by_parent["input/B/图纸.zip"]["parent_sha256"]
    assert by_parent["input/A/图纸.zip"]["status"] == "registered"
    assert by_parent["input/B/图纸.zip"]["status"] == "registered"


def test_zip_withdrawn_parent_invalidates_derived_only(tmp_path) -> None:
    """S63：父包撤回后其派生失效，另一标段派生保持；缓存残留不算有效。"""
    project = _make_project(tmp_path)
    _write_zip(project / "input" / "A" / "图纸.zip", {"图纸.txt": "A标段".encode("utf-8")})
    _write_zip(project / "input" / "B" / "图纸.zip", {"图纸.txt": "B标段".encode("utf-8")})
    index_inputs(project, unpack_zip=True)
    (project / "input" / "A" / "图纸.zip").unlink()
    index_inputs(project, unpack_zip=True)
    derived = [s for s in _load_sources(project) if s.get("origin") == "unpacked_zip"]
    by_parent = {s["parent_path"]: s for s in derived}
    assert by_parent["input/A/图纸.zip"]["status"] == "missing"
    assert "父包" in by_parent["input/A/图纸.zip"]["notes"]
    assert by_parent["input/B/图纸.zip"]["status"] == "registered"


def test_zip_derived_invalid_when_unpack_disabled(tmp_path) -> None:
    """S63：本次未启用解包时旧派生不采信（标 missing 并提示加 --unpack-zip）。"""
    project = _make_project(tmp_path)
    _write_zip(project / "input" / "pack.zip", {"a.txt": b"hello"})
    index_inputs(project, unpack_zip=True)
    index_inputs(project, unpack_zip=False)
    derived = [s for s in _load_sources(project) if s.get("origin") == "unpacked_zip"]
    assert derived
    assert all(s["status"] == "missing" for s in derived)


def test_inspect_zip_archive_readonly(tmp_path) -> None:
    project = _make_project(tmp_path)
    zip_path = _write_zip(
        project / "input" / "pack.zip",
        {"a.txt": b"hi", "b.pdf": b"%PDF-fake", "c.txt": b"yo"},
    )
    info = inspect_zip_archive(zip_path)
    assert info["file_count"] == 3
    assert info["extensions"] == {".pdf": 1, ".txt": 2}
    assert info["sha256"] == _sha256(zip_path)
