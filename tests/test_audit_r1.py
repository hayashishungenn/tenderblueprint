"""R1 回归：十二项 P0 修复（任务书 2026-12-14-code-audit-remediation）。

合成数据 only；不读真实基料、不联网、不含本机私有路径。
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import zipfile
from pathlib import Path

import pytest

from tenderblueprint.planning.work_packages import compile_work_package_plan
from tenderblueprint.typesetting.document import _markdown_to_typst, _md_inline
from tenderblueprint.workflow.state import (
    ProjectError,
    assert_within,
    guarded_rmtree_quiet,
    validate_single_name,
)


# ---------------------------------------------------------------------------
# R1.0 公共文件系统安全辅助
# ---------------------------------------------------------------------------

def test_validate_single_name_rejects_traversal() -> None:
    for bad in ("", "../x", "..\\x", "a/b", "a\\b", "..", ".", "C:evil", "a\x01b"):
        with pytest.raises(ProjectError) as exc:
            validate_single_name(bad)
        assert exc.value.code == "unsafe_name"
    assert validate_single_name("src-1") == "src-1"
    assert validate_single_name("imported", pattern=re.compile(r"[A-Za-z0-9_-]+")) == "imported"
    with pytest.raises(ProjectError):
        validate_single_name("has space", pattern=re.compile(r"[A-Za-z0-9_-]+"))


def test_assert_within_strict(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    child = root / "child"
    assert assert_within(child, root) == child.resolve()
    with pytest.raises(ProjectError) as exc:
        assert_within(root, root)
    assert exc.value.code == "unsafe_path"
    assert assert_within(root, root, allow_equal=True) == root.resolve()
    with pytest.raises(ProjectError):
        assert_within(tmp_path / "outside", root)


def test_guarded_rmtree_rejects_root_itself(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    (allowed / "keep.txt").write_text("synthetic keep", encoding="utf-8")
    assert guarded_rmtree_quiet(allowed, allowed_roots=[allowed]) is False
    assert (allowed / "keep.txt").is_file()


def test_guarded_rmtree_rejects_forbidden_root(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    target = allowed / "staging-x"
    target.mkdir(parents=True)
    (target / "a.txt").write_text("synthetic", encoding="utf-8")
    assert guarded_rmtree_quiet(
        target, allowed_roots=[allowed], forbidden_roots=[allowed]
    ) is False
    assert target.is_dir()


def test_guarded_rmtree_rejects_subtree_link(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    target = allowed / "staging-y"
    target.mkdir(parents=True)
    outside = tmp_path / "outside.txt"
    outside.write_text("synthetic outside", encoding="utf-8")
    link = target / "evil-link"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("本机不支持符号链接")
    assert guarded_rmtree_quiet(target, allowed_roots=[allowed]) is False
    assert target.is_dir() and link.exists() or link.is_symlink()
    assert outside.is_file()


# ---------------------------------------------------------------------------
# R1.1 Markdown 行内/围栏代码注入
# ---------------------------------------------------------------------------

def test_inline_code_uses_raw_literal_not_single_backtick() -> None:
    out = _md_inline("说明 ``a`#read(\"/etc/passwd\")`` 与 `C:\\bin\\x` 结束", "ch.md", 1)
    assert "#raw(" in out
    # 内容在 #raw("...") 字面量内原样保留，不以裸反引号定界输出
    assert '#raw("a`#read' in out
    assert not out.startswith("`")
    # 反斜杠落盘为 JSON 转义 \\ 表示单个反斜杠（旧实现对 Typst
    # raw span 做双写会把字面量变成两个反斜杠）
    assert "C:\\\\bin" in out


def test_fenced_code_uses_raw_block() -> None:
    converted, _w = _markdown_to_typst(
        "# 代码\n\n```python\nprint(`x`)\n#read(\"/etc/passwd\")\npath = 'C:\\\\bin'\n```\n",
        "ch.md",
    )
    assert "#raw(" in converted and "block: true" in converted
    assert "#read" in converted
    assert "```python" not in converted


# ---------------------------------------------------------------------------
# R1.5 跨单位换算
# ---------------------------------------------------------------------------

def _km_payload() -> dict:
    return {
        "case_id": "r1-km",
        "title": "km 工程量配 m 生产率（合成）",
        "contract": {"start_date": "2026-12-14", "deadline_date": "2027-01-31"},
        "units": [
            {"unit_id": "u-m", "symbol": "m", "aliases": ["米"], "dimension": "length",
             "base_unit": "m", "factor_to_base": 1},
            {"unit_id": "u-km", "symbol": "km", "aliases": ["千米"], "dimension": "length",
             "base_unit": "m", "factor_to_base": 1000},
        ],
        "segments": [{"segment_id": "S1", "name": "一段", "location": "合成段"}],
        "work_packages": [
            {
                "work_package_id": "W1",
                "name": "管道安装",
                "segment_id": "S1",
                "process_id": "install",
                "quantity": 2,
                "unit": "km",
                "crew": {
                    "crew_id": "c1",
                    "members": [{"trade": "安装工", "headcount_per_shift": 10}],
                },
                "productivity": {
                    "value": 100,
                    "unit": "m/人·工日",
                    "basis": "person_day",
                    "source_type": "enterprise_actual",
                    "source_ref": "合成企业实绩样例（非真实企业数据）",
                },
                "machinery": [
                    {
                        "name": "吊车",
                        "quantity": 1,
                        "unit": "台",
                        "output_per_shift": 1000,
                        "output_unit": "m/台班",
                    }
                ],
                "predecessors": [],
            }
        ],
        "resource_limits": [],
    }


def test_km_quantity_converts_to_metre_productivity() -> None:
    result = compile_work_package_plan(_km_payload())
    assert result["status"] == "ok", result["issues"]
    wp = result["work_packages"]["work_packages"][0]
    # 2 km = 2000 m；2000/100 = 20 工日；10 人 → ceil(20/10)=2 工作日。
    assert wp["man_days_nominal"] == 20
    assert wp["duration_days"] == 2


def test_missing_factor_rejects_cross_unit_division() -> None:
    payload = _km_payload()
    for unit in payload["units"]:
        unit.pop("factor_to_base", None)
    result = compile_work_package_plan(payload)
    codes = {i["code"] for i in result["issues"] if i.get("severity") == "error"}
    assert "unit_mismatch" in codes


# ---------------------------------------------------------------------------
# R1.6 净高竖直射线重心权重
# ---------------------------------------------------------------------------

def test_vertical_z_weight_order_on_tilted_triangle() -> None:
    np = pytest.importorskip("numpy")
    from tenderblueprint.models.coordination import _vertical_z_at

    entry = {
        "verts": np.array([[0.0, 0.0, 3.0], [1.0, 0.0, 4.0], [0.0, 1.0, 5.0]]),
        "faces": np.array([[0, 1, 2]]),
    }
    zs = _vertical_z_at(entry, 0.25, 0.25, None)
    assert len(zs) == 1
    # 平面 z = 3 + x + 2y；(0.25,0.25) → 3.75。旧错位权重给出其他值。
    assert zs[0] == pytest.approx(3.75, abs=1e-9)
    zs2 = _vertical_z_at(entry, 0.0, 0.0, None)
    assert zs2[0] == pytest.approx(3.0, abs=1e-9)
    zs3 = _vertical_z_at(entry, 1.0, 0.0, None)
    assert zs3[0] == pytest.approx(4.0, abs=1e-9)


# ---------------------------------------------------------------------------
# R1.7 STEP HLR SVG viewBox
# ---------------------------------------------------------------------------

def test_step_viewbox_covers_flipped_y() -> None:
    # 直接校验修复后的 viewBox 公式：y∈[10,20] 时 -y∈[-20,-10] 须在视口内。
    min_x, max_x, min_y, max_y = 0.0, 5.0, 10.0, 20.0
    width, height = max_x - min_x, max_y - min_y
    pad = 0.05 * max(width, height)
    vb_y0 = -max_y - pad
    vb_y1 = vb_y0 + height + 2 * pad
    assert vb_y0 <= -20.0 and -10.0 <= vb_y1


@pytest.mark.skipif(
    importlib.util.find_spec("OCP") is None,
    reason="需要 OCP（extra: cad）",
)
def test_step_hlr_viewbox_contains_all_points(tmp_path: Path) -> None:
    from tenderblueprint.models import build_synthetic_step, read_step_model

    path = build_synthetic_step(tmp_path / "box.step")
    report = read_step_model(path, svg_projection="top")
    svg = report["svg"]
    m = re.search(r'viewBox="([^"]+)"', svg)
    assert m
    vx, vy, vw, vh = (float(v) for v in m.group(1).split())
    pts = re.findall(r'points="([^"]+)"', svg)
    assert pts
    for group in pts:
        for pair in group.split():
            x, y = (float(v) for v in pair.split(","))
            assert vx - 1e-6 <= x <= vx + vw + 1e-6
            assert vy - 1e-6 <= y <= vy + vh + 1e-6


# ---------------------------------------------------------------------------
# R1.3 style-import 路径遍历
# ---------------------------------------------------------------------------

def test_style_import_rejects_traversal(tmp_path: Path) -> None:
    from tenderblueprint.cli import main
    from tenderblueprint.workflow.state import init_project

    init_project(tmp_path, name="样式遍历合成")
    for extra in (
        ["--source", "../x"],
        ["--source", "src-1", "--name", "../../evil"],
    ):
        argv = ["style-import", "--project", str(tmp_path), "--mode", "document"]
        if "--name" not in extra:
            argv += extra
        else:
            argv = ["style-import", "--project", str(tmp_path), "--mode", "document"] + extra
        assert main(argv) == 1
    assert not (tmp_path.parent / "evil.json").exists()
    assert not (tmp_path / "evil.json").exists()


def test_style_import_corrupt_json_rejected(tmp_path: Path) -> None:
    from tenderblueprint.cli import main
    from tenderblueprint.workflow.state import init_project

    init_project(tmp_path, name="样式坏JSON合成")
    style = tmp_path / "analysis" / "text" / "src-1" / "style.json"
    style.parent.mkdir(parents=True)
    style.write_text("{ not json", encoding="utf-8")
    assert main([
        "style-import", "--project", str(tmp_path), "--source", "src-1",
        "--mode", "document", "--json",
    ]) == 1


# ---------------------------------------------------------------------------
# R1.2 暗标 XMP
# ---------------------------------------------------------------------------

def test_xmp_creator_hit_blocks_anonymity(tmp_path: Path) -> None:
    from tenderblueprint.quality.anonymity import inspect_pdf_anonymity

    target = tmp_path / "xmp.pdf"
    xmp_xml = (
        '<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        "<dc:creator><rdf:Seq><rdf:li>合成投标人甲</rdf:li></rdf:Seq></dc:creator>\n"
        "</rdf:Description></rdf:RDF></x:xmpmeta>\n"
        '<?xpacket end="w"?>'
    )
    try:
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, NameObject
    except ImportError:
        pytest.skip("需要 pypdf")
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    stream = DecodedStreamObject()
    stream.set_data(xmp_xml.encode("utf-8"))
    metadata_ref = writer._add_object(stream)  # noqa: SLF001 - 合成夹具
    writer.root_object[NameObject("/Metadata")] = metadata_ref
    stream_ref = writer.root_object["/Metadata"].get_object()
    stream_ref.update({
        NameObject("/Type"): NameObject("/Metadata"),
        NameObject("/Subtype"): NameObject("/XML"),
    })
    with target.open("wb") as fh:
        writer.write(fh)
    terms = {
        "合成投标人甲": {
            "term": "合成投标人甲", "category": "test", "severity": "P0", "source": "test",
        }
    }
    result = inspect_pdf_anonymity(target, terms)
    assert result["hit_count"] >= 1
    assert any(h["term"] == "合成投标人甲" for h in result["hits"])


# ---------------------------------------------------------------------------
# R1.9 OCR 回环与重定向
# ---------------------------------------------------------------------------

def test_ollama_config_rejects_non_loopback() -> None:
    from tenderblueprint.distill.book_ocr import OllamaConfig

    with pytest.raises(ValueError, match="回环"):
        OllamaConfig(base_url="http://example.com:11434")
    OllamaConfig(base_url="http://127.0.0.1:11434")  # 不抛


def test_book_cards_rejects_non_loopback_endpoint() -> None:
    from tenderblueprint.distill.book_cards import BookCardError, OllamaChatClient

    with pytest.raises(BookCardError):
        OllamaChatClient("synthetic-model", endpoint="http://example.com:11434")


def test_no_redirect_handler_blocks_redirect() -> None:
    import urllib.error

    from tenderblueprint.distill.book_ocr import _NoRedirectHandler

    handler = _NoRedirectHandler()
    with pytest.raises(urllib.error.URLError):
        handler.redirect_request(None, None, 302, "Found", {}, "http://example.com/x")


# ---------------------------------------------------------------------------
# R1.10 ZIP 流式解压上限
# ---------------------------------------------------------------------------

def test_zip_stream_member_limit_no_residue(tmp_path: Path) -> None:
    from tenderblueprint.distill.package import PackageError, _extract_zip_safely

    archive = tmp_path / "bomb.zip"
    payload = b"A" * 300_000
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.txt", payload)
    dest = tmp_path / "out"
    dest.mkdir()
    limits = {"max_members": 10, "max_total_bytes": 10_000_000, "max_member_bytes": 100_000}
    with pytest.raises(PackageError) as exc:
        _extract_zip_safely(archive, dest, limits)
    assert exc.value.code == "archive_member_too_large"
    assert not (dest / "big.txt").exists()


def test_zip_stream_total_limit_no_residue(tmp_path: Path) -> None:
    from tenderblueprint.distill.package import PackageError, _extract_zip_safely

    archive = tmp_path / "total.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("a.txt", b"B" * 80_000)
        zf.writestr("b.txt", b"C" * 80_000)
    dest = tmp_path / "out2"
    dest.mkdir()
    limits = {"max_members": 10, "max_total_bytes": 120_000, "max_member_bytes": 10_000_000}
    with pytest.raises(PackageError) as exc:
        _extract_zip_safely(archive, dest, limits)
    assert exc.value.code == "archive_too_large"
    assert not (dest / "b.txt").exists()


# ---------------------------------------------------------------------------
# R1.12 工作区归属保护
# ---------------------------------------------------------------------------

def _minimal_module() -> tuple[list[dict], dict[str, dict[str, str]]]:
    from tenderblueprint.distill.modules import make_block_record, make_module

    block = make_block_record(
        "b01",
        "retained",
        [{"source_id": "dst-aaaaaaaaaaaa", "locator": {"paragraph": 1}}],
        reason="合成底稿原句保留",
    )
    module = make_module(
        "synthetic.mod",
        topics=["合成"],
        blocks=[block],
        visual={"layout": "continuous", "blocks": ["b01"]},
    )
    return [module], {"synthetic.mod": {"b01": "合成正文一句。"}}


def test_write_workspace_refuses_unowned_nonempty_dir(tmp_path: Path) -> None:
    from tenderblueprint.distill.modules import ModuleDistillError, write_module_workspace

    modules, texts = _minimal_module()
    target = tmp_path / "unrelated"
    target.mkdir()
    (target / "keep-me.txt").write_text("无关文件", encoding="utf-8")
    with pytest.raises(ModuleDistillError) as exc:
        write_module_workspace(modules, texts, target)
    assert exc.value.code == "workspace_unowned"
    assert (target / "keep-me.txt").read_text(encoding="utf-8") == "无关文件"


def test_import_release_rejects_symlink_library(tmp_path: Path) -> None:
    from tenderblueprint.distill.package import PackageError, import_release

    real = tmp_path / "real-lib"
    real.mkdir()
    link = tmp_path / "link-lib"
    try:
        os.symlink(real, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("本机不支持目录符号链接")
    with pytest.raises(PackageError) as exc:
        import_release(tmp_path / "missing.zip", link)
    assert exc.value.code == "symlink_forbidden"
