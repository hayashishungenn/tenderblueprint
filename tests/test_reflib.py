"""S02 本地参考库测试：全部合成数据（临时目录树），覆盖多根/中文名/空格/占位/
损坏/加密/链接逃逸/增量更新/近重复/脱敏投影/独立脚本仓外调用。

真实参考根、真实文件名与真实索引不进测试；原文件只读经字节与 mtime 对照核实。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from tenderblueprint.reflib import (
    LibraryConfig,
    ReferenceRoot,
    ReflibError,
    get_sample,
    index_path_for,
    list_samples,
    load_config,
    load_index,
    public_list_item,
    sample_id_for,
    save_config,
    scan_library,
    select_samples,
)

REFLIB_SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "tenderblueprint" / "scripts" / "reflib.py"


def write_config(tmp_path: Path, roots: list[ReferenceRoot]) -> tuple[Path, LibraryConfig]:
    cfg = LibraryConfig(roots=roots, index_dir=str(tmp_path / "private-index"))
    cfg_path = tmp_path / "reference-library.json"
    save_config(cfg, cfg_path)
    loaded, _ = load_config(cfg_path)
    return cfg_path, loaded


def make_pdf(path: Path, pages: int = 2) -> Path:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def make_docx_zip(path: Path, text: str = "合成正文") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="x"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>',
        )
    return path


def make_xlsx_zip(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml", "<workbook/>")
        zf.writestr("xl/worksheets/sheet1.xml", "<worksheet/>")
    return path


def make_root(tmp_path: Path, name: str = "根A") -> Path:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    return root


def snapshot_tree(root: Path) -> dict[str, tuple[bytes, int]]:
    snap = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            snap[p.relative_to(root).as_posix()] = (p.read_bytes(), p.stat().st_mtime_ns)
    return snap


def test_config_validation(tmp_path: Path) -> None:
    with pytest.raises(ReflibError) as missing:
        load_config(tmp_path / "不存在.json")
    assert missing.value.code == "config_missing"

    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps({"version": 1, "roots": [{"id": "root-a", "path": "X", "sensitivity": "错"}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    with pytest.raises(ReflibError) as exc:
        load_config(bad)
    assert exc.value.code == "config_invalid"

    dup = tmp_path / "dup.json"
    dup.write_text(
        json.dumps({"version": 1, "roots": [
            {"id": "same", "path": "X"},
            {"id": "same", "path": "Y"},
        ]}, ensure_ascii=False),
        encoding="utf-8",
    )
    with pytest.raises(ReflibError) as exc2:
        load_config(dup)
    assert exc2.value.code == "config_invalid"
    assert "重复" in str(exc2.value)


def test_scan_multiroot_chinese_space_placeholder_corrupt(tmp_path: Path) -> None:
    root_a = make_root(tmp_path, "历史参考 根A")
    make_pdf(root_a / "暖通工程施工组织设计 定稿.pdf")
    make_docx_zip(root_a / "机电 安装 专项方案.docx")
    (root_a / "未下载的施工组织设计.pdf.baiduyun").write_bytes(b"placeholder-bytes")
    (root_a / "损坏文件.pdf").write_bytes(b"this is not a pdf at all")
    (root_a / "空文件.txt").write_bytes(b"")
    (root_a / "说明.md").write_text("# 合成说明\n", encoding="utf-8")

    root_b = make_root(tmp_path, "根B")
    make_xlsx_zip(root_b / "工程量清单.xlsx")

    _, cfg = write_config(tmp_path, [
        ReferenceRoot(id="root-a", path=str(root_a)),
        ReferenceRoot(id="root-b", path=str(root_b)),
    ])
    before_a = snapshot_tree(root_a)
    before_b = snapshot_tree(root_b)

    summary = scan_library(cfg, tmp_path / "reference-library.json")
    assert summary["totals"]["files"] == 7
    assert summary["totals"]["by_type"]["pdf"] == 3  # 正式PDF + 占位(底层pdf) + 损坏(按扩展名识别)
    statuses = summary["totals"]["by_readable_status"]
    assert statuses["placeholder"] == 1
    assert statuses["corrupt"] == 1
    assert statuses["empty"] == 1
    assert statuses["readable"] >= 3

    index = load_index(index_path_for(cfg, tmp_path / "reference-library.json"))
    by_rel = {e["rel_path"]: e for e in index["entries"]}
    pdf_entry = by_rel["暖通工程施工组织设计 定稿.pdf"]
    assert pdf_entry["readable_status"] == "readable"
    assert pdf_entry["page_count"] == 2
    assert pdf_entry["discipline"] == "暖通"
    assert pdf_entry["category_hint"] == "施工组织设计"
    assert pdf_entry["version_hint"] == "final_candidate"
    assert by_rel["未下载的施工组织设计.pdf.baiduyun"]["sha256"] is None
    assert by_rel["未下载的施工组织设计.pdf.baiduyun"]["readable_status"] == "placeholder"

    # 脱敏投影：永不含路径/文件名
    public = list_samples(index)
    assert public
    for item in public:
        assert "rel_path" not in item and "path_abs" not in item and "file_name" not in item
    dumped = json.dumps(public, ensure_ascii=False)
    assert "暖通工程" not in dumped
    assert str(root_a) not in dumped

    # 原文件只读：字节与 mtime 完全不变（索引写在私有目录，参考根内无新增文件）
    assert snapshot_tree(root_a) == before_a
    assert snapshot_tree(root_b) == before_b


def test_encrypted_pdf_and_ole_office(tmp_path: Path) -> None:
    from pypdf import PdfWriter

    root = make_root(tmp_path)
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.encrypt(user_password="synthetic-secret")
    enc = root / "加密施工组织设计.pdf"
    with enc.open("wb") as fh:
        writer.write(fh)
    (root / "加密文档.docx").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 32)

    _, cfg = write_config(tmp_path, [ReferenceRoot(id="root-a", path=str(root))])
    scan_library(cfg, tmp_path / "reference-library.json")
    index = load_index(index_path_for(cfg, tmp_path / "reference-library.json"))
    by_rel = {e["rel_path"]: e for e in index["entries"]}
    assert by_rel["加密施工组织设计.pdf"]["readable_status"] == "encrypted"
    assert by_rel["加密文档.docx"]["readable_status"] == "encrypted"


def test_incremental_update_removed_and_unchanged(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    a = root / "施工组织设计A.pdf"
    b = root / "施工组织设计B.pdf"
    make_pdf(a, pages=1)
    make_pdf(b, pages=3)
    _, cfg = write_config(tmp_path, [ReferenceRoot(id="root-a", path=str(root))])
    cfg_path = tmp_path / "reference-library.json"

    first = scan_library(cfg, cfg_path)
    assert first["totals"]["added"] == 2
    second = scan_library(cfg, cfg_path)
    assert second["totals"]["added"] == 0
    assert second["totals"]["unchanged"] == 2

    # 修改 A：内容与 mtime 都变 → updated；删除 B → removed
    make_pdf(a, pages=5)
    st = a.stat()
    os.utime(a, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    b.unlink()
    third = scan_library(cfg, cfg_path)
    assert third["totals"]["updated"] == 1
    assert third["totals"]["removed"] == 1
    index = load_index(index_path_for(cfg, cfg_path))
    assert len(index["entries"]) == 1
    assert index["entries"][0]["page_count"] == 5
    assert index["removed"][0]["rel_path"] == "施工组织设计B.pdf"


def test_exact_and_near_duplicates(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    payload = make_pdf(root / "暖通施工方案 草稿.pdf", pages=1).read_bytes()
    (root / "暖通施工方案 定稿.pdf").write_bytes(payload)  # 精确重复
    make_pdf(root / "暖通施工方案.pdf", pages=4)  # 同主干异内容 → 近重复版本
    _, cfg = write_config(tmp_path, [ReferenceRoot(id="root-a", path=str(root))])
    scan_library(cfg, tmp_path / "reference-library.json")
    index = load_index(index_path_for(cfg, tmp_path / "reference-library.json"))
    by_rel = {e["rel_path"]: e for e in index["entries"]}
    assert by_rel["暖通施工方案 草稿.pdf"]["duplicate_kind"] in ("exact_hash", "near_name_version")
    assert by_rel["暖通施工方案 草稿.pdf"]["exact_duplicate_group"]
    assert by_rel["暖通施工方案.pdf"]["near_duplicate_group"]
    assert by_rel["暖通施工方案.pdf"]["duplicate_kind"] == "near_name_version"
    # 草稿候选标记只来自文件名暗示
    assert by_rel["暖通施工方案 草稿.pdf"]["is_draft_hint"] is True
    assert by_rel["暖通施工方案 定稿.pdf"]["version_hint"] == "final_candidate"


def test_symlink_escape_not_read(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    outside = tmp_path / "根外秘密.pdf"
    make_pdf(outside, pages=1)
    link = root / "指向根外的链接.pdf"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("当前环境无法创建符号链接（权限），跳过逃逸用例")
    make_pdf(root / "正常文件.pdf", pages=1)
    _, cfg = write_config(tmp_path, [ReferenceRoot(id="root-a", path=str(root))])
    scan_library(cfg, tmp_path / "reference-library.json")
    index = load_index(index_path_for(cfg, tmp_path / "reference-library.json"))
    by_rel = {e["rel_path"]: e for e in index["entries"]}
    entry = by_rel["指向根外的链接.pdf"]
    assert entry["readable_status"] == "symlink_escape"
    assert entry["sha256"] is None


def test_junction_escape_not_followed(tmp_path: Path) -> None:
    """Windows 目录联接（junction）无需管理员即可创建：R2.3.11 后联接目录
    在遍历层剪枝（is_link_or_junction + resolve 不越根校验），联接内文件
    不入索引、不可读；无联接时正常文件仍可读。"""
    if os.name != "nt":
        pytest.skip("junction 仅 Windows")
    root = make_root(tmp_path)
    outside = tmp_path / "根外目录"
    outside.mkdir()
    make_pdf(outside / "根外文件.pdf", pages=1)
    link = root / "联接目录"
    proc = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
        capture_output=True, text=True, encoding="gb18030", errors="replace", timeout=60,
    )
    if proc.returncode != 0:
        pytest.skip(f"无法创建目录联接: {proc.stderr.strip()[:120]}")
    make_pdf(root / "正常文件.pdf", pages=1)
    _, cfg = write_config(tmp_path, [ReferenceRoot(id="root-a", path=str(root))])
    scan_library(cfg, tmp_path / "reference-library.json")
    index = load_index(index_path_for(cfg, tmp_path / "reference-library.json"))
    # R2.3.11：联接目录被剪枝，联接内文件不登记（不读内容、不哈希），
    # 也不残留任何指向根外的条目；正常文件仍唯一可读。
    assert all("联接目录" not in (e.get("rel_path") or "") for e in index["entries"])
    assert all("根外文件" not in (e.get("rel_path") or "") for e in index["entries"])
    readable = [e for e in index["entries"] if e["readable_status"] == "readable"]
    assert len(readable) == 1


def test_select_and_show(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    make_pdf(root / "暖通工程施工组织设计.pdf", pages=6)
    make_docx_zip(root / "房建施工组织设计.docx")
    _, cfg = write_config(tmp_path, [ReferenceRoot(id="root-a", path=str(root))])
    scan_library(cfg, tmp_path / "reference-library.json")
    index = load_index(index_path_for(cfg, tmp_path / "reference-library.json"))

    hits = select_samples(index, query="暖通 施工组织设计", limit=5)
    assert hits and hits[0]["discipline"] == "暖通"
    assert hits[0]["score"] >= 3
    # 检索结果脱敏：无路径字段
    assert "rel_path" not in hits[0] and "path_abs" not in hits[0]
    filtered = select_samples(index, discipline="房建", file_type="docx", limit=5)
    assert len(filtered) == 1

    shown = get_sample(index, hits[0]["sample_id"])
    assert shown["rel_path"].endswith("暖通工程施工组织设计.pdf")
    with pytest.raises(ReflibError) as exc:
        get_sample(index, "ref-不存在的样本")
    assert exc.value.code == "sample_not_found"


def test_reference_root_unavailable(tmp_path: Path) -> None:
    _, cfg = write_config(tmp_path, [
        ReferenceRoot(id="missing", path=str(tmp_path / "不存在的根")),
    ])
    with pytest.raises(ReflibError) as exc:
        scan_library(cfg, tmp_path / "reference-library.json")
    assert exc.value.code == "reference_root_unavailable"

    ok_root = make_root(tmp_path, "可用根")
    make_pdf(ok_root / "可用.pdf", pages=1)
    _, cfg2 = write_config(tmp_path, [
        ReferenceRoot(id="missing", path=str(tmp_path / "不存在的根")),
        ReferenceRoot(id="ok", path=str(ok_root)),
    ])
    summary = scan_library(cfg2, tmp_path / "reference-library.json")
    by_id = {r["root_id"]: r for r in summary["roots"]}
    assert by_id["missing"]["status"] == "reference_root_unavailable"
    assert by_id["ok"]["status"] == "ok"
    assert summary["totals"]["files"] == 1


def test_sample_id_stable_and_public_item_shape(tmp_path: Path) -> None:
    assert sample_id_for("root-a", "a/b.pdf") == sample_id_for("root-a", "a/b.pdf")
    assert sample_id_for("root-a", "a/b.pdf") != sample_id_for("root-b", "a/b.pdf")
    item = public_list_item({
        "sample_id": "ref-x", "root_id": "root-a", "rel_path": "秘密/文件.pdf",
        "path_abs": "D:/秘密/文件.pdf", "file_name": "文件.pdf",
        "ext": "pdf", "file_type": "pdf", "readable_status": "readable",
    })
    assert "rel_path" not in item and "path_abs" not in item and "file_name" not in item


def test_script_cli_from_other_cwd(tmp_path: Path) -> None:
    if not REFLIB_SCRIPT.is_file():
        pytest.skip("reflib.py 不存在")
    work = tmp_path / "别的工作目录"
    work.mkdir()
    config_path = tmp_path / "private" / "reference-library.json"
    root = make_root(tmp_path, "仓外参考根")
    make_pdf(root / "暖通工程施工组织设计.pdf", pages=2)

    init = subprocess.run(
        [sys.executable, str(REFLIB_SCRIPT), "init-config", "--config", str(config_path)],
        cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    assert init.returncode == 0, init.stderr

    data = json.loads(config_path.read_text(encoding="utf-8"))
    data["index_dir"] = str(tmp_path / "private-index")
    data["roots"] = [{"id": "ext-root", "path": str(root)}]
    config_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    scan = subprocess.run(
        [sys.executable, str(REFLIB_SCRIPT), "scan", "--config", str(config_path), "--json"],
        cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    assert scan.returncode == 0, scan.stderr
    summary = json.loads(scan.stdout)
    assert summary["totals"]["files"] == 1
    assert str(root) not in scan.stdout  # 公开摘要不含真实路径

    lst = subprocess.run(
        [sys.executable, str(REFLIB_SCRIPT), "list", "--config", str(config_path), "--json"],
        cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    assert lst.returncode == 0, lst.stderr
    items = json.loads(lst.stdout)
    assert len(items) == 1 and "rel_path" not in items[0]
    sample_id = items[0]["sample_id"]

    show = subprocess.run(
        [sys.executable, str(REFLIB_SCRIPT), "show", sample_id, "--config", str(config_path), "--json"],
        cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    assert show.returncode == 0, show.stderr
    assert "暖通工程施工组织设计.pdf" in json.loads(show.stdout)["rel_path"]

    sel = subprocess.run(
        [sys.executable, str(REFLIB_SCRIPT), "select", "暖通", "--config", str(config_path), "--json"],
        cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    assert sel.returncode == 0, sel.stderr
    assert json.loads(sel.stdout)[0]["sample_id"] == sample_id
