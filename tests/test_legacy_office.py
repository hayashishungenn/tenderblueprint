"""S59 旧版 Office 转换测试：映射、隔离、缓存、降级与 ingest 端到端。

不依赖本机 LibreOffice 是否安装：转换子进程用 monkeypatch 伪造，
仅缓存命中/映射拒绝等纯逻辑路径直接调用真实实现。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tenderblueprint.cli import main, run_doctor
from tenderblueprint.ingest import legacy_office
from tenderblueprint.ingest.indexer import index_inputs
from tenderblueprint.ingest.sheets import extract_sheets
from tenderblueprint.workflow.state import init_project


def _fake_success_run(captured: dict):
    """伪造成功的 soffice 子进程：按 --convert-to/--outdir 把源复制为目标文件。"""

    def _run(cmd, **kwargs):
        captured["cmd"] = list(cmd)
        captured["kwargs"] = kwargs

        class Proc:
            returncode = 0
            stdout = ""
            stderr = ""

        convert_to = cmd[cmd.index("--convert-to") + 1]
        outdir = Path(cmd[cmd.index("--outdir") + 1])
        src = Path(cmd[-1])
        outdir.mkdir(parents=True, exist_ok=True)
        (outdir / f"{src.stem}.{convert_to}").write_bytes(b"converted-bytes")

        return Proc()

    return _run


def _make_docx_bytes(tmp_path: Path, text: str = "转换后正文") -> bytes:
    pytest.importorskip("docx")
    import docx

    doc = docx.Document()
    doc.add_paragraph(text)
    out = tmp_path / "seed.docx"
    doc.save(out)
    return out.read_bytes()


def test_legacy_map() -> None:
    assert legacy_office.LEGACY_OFFICE_MAP == {
        ".doc": "docx",
        ".ppt": "pptx",
        ".xls": "xlsx",
    }


def test_unsupported_extension_rejected(tmp_path) -> None:
    src = tmp_path / "note.txt"
    src.write_bytes(b"plain text")
    result = legacy_office.convert_legacy_office(src, tmp_path / "converted")
    assert result.path is None
    assert result.error and "不支持" in result.error
    assert result.converter == "libreoffice"


def test_missing_soffice_degrades(tmp_path, monkeypatch) -> None:
    src = tmp_path / "plan.doc"
    src.write_bytes(b"fake-doc-bytes")
    monkeypatch.setattr(legacy_office, "find_soffice", lambda: None)
    monkeypatch.delenv("TENDERBLUEPRINT_SOFFICE_BIN", raising=False)
    result = legacy_office.convert_legacy_office(src, tmp_path / "converted")
    assert result.path is None
    assert result.error and "未找到 LibreOffice" in result.error

    ok, detail = legacy_office.legacy_office_available()
    assert ok is False
    assert "LibreOffice" in detail


def test_env_override_missing_falls_back(tmp_path, monkeypatch) -> None:
    # 环境变量指向不存在路径时视为未配置，继续走后续查找（最终 None）。
    monkeypatch.setenv("TENDERBLUEPRINT_SOFFICE_BIN", str(tmp_path / "nope.exe"))
    monkeypatch.setattr(legacy_office.shutil, "which", lambda name: None)
    monkeypatch.setattr(
        legacy_office,
        "_WINDOWS_SOFFICE_PATHS",
        (tmp_path / "Program Files" / "LibreOffice" / "program" / "soffice.exe",),
    )
    assert legacy_office.find_soffice() is None


def test_env_override_found(tmp_path, monkeypatch) -> None:
    exe = tmp_path / "fake-soffice.exe"
    exe.write_bytes(b"MZ")
    monkeypatch.setenv("TENDERBLUEPRINT_SOFFICE_BIN", str(exe))
    assert legacy_office.find_soffice() == str(exe.resolve())


def test_user_installation_isolation_and_timeout_arg(tmp_path, monkeypatch) -> None:
    src = tmp_path / "plan.doc"
    src.write_bytes(b"fake-doc")
    exe = tmp_path / "soffice.exe"
    exe.write_bytes(b"MZ")
    captured: dict = {}
    monkeypatch.setattr(
        legacy_office.subprocess, "run", _fake_success_run(captured)
    )
    result = legacy_office.convert_legacy_office(
        src, tmp_path / "converted", soffice_bin=str(exe), timeout=7
    )
    assert result.path is not None and result.path.is_file()
    cmd = captured["cmd"]
    assert cmd[0] == str(exe.resolve())
    assert any(
        arg.startswith("-env:UserInstallation=file://") for arg in cmd
    ), cmd
    assert "--headless" in cmd
    assert cmd[cmd.index("--convert-to") + 1] == "docx"
    # 源路径必须已 resolve 为绝对路径（防前导 - 注入）
    assert Path(cmd[-1]).is_absolute()
    assert captured["kwargs"]["timeout"] == 7
    assert captured["kwargs"]["encoding"] == "utf-8"
    # 原文件不改动
    assert src.read_bytes() == b"fake-doc"


def test_nonzero_exit_and_timeout(tmp_path, monkeypatch) -> None:
    src = tmp_path / "plan.xls"
    src.write_bytes(b"fake-xls")
    exe = tmp_path / "soffice.exe"
    exe.write_bytes(b"MZ")

    def run_fail(cmd, **kwargs):
        class Proc:
            returncode = 3
            stdout = ""
            stderr = "boom conversion failed\nsecond line"

        return Proc()

    monkeypatch.setattr(legacy_office.subprocess, "run", run_fail)
    result = legacy_office.convert_legacy_office(
        src, tmp_path / "converted", soffice_bin=str(exe)
    )
    assert result.path is None
    assert "退出码 3" in (result.error or "")
    assert "boom conversion failed" in (result.error or "")

    def run_timeout(cmd, **kwargs):
        raise legacy_office.subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    monkeypatch.setattr(legacy_office.subprocess, "run", run_timeout)
    result = legacy_office.convert_legacy_office(
        src, tmp_path / "converted", soffice_bin=str(exe), timeout=5
    )
    assert result.path is None
    assert "超时" in (result.error or "")


def test_same_hash_cache_reuse(tmp_path, monkeypatch) -> None:
    src = tmp_path / "plan.doc"
    src.write_bytes(b"stable-content")
    exe = tmp_path / "soffice.exe"
    exe.write_bytes(b"MZ")
    calls = {"n": 0}

    def run_count(cmd, **kwargs):
        calls["n"] += 1
        return _fake_success_run({})(cmd, **kwargs)

    monkeypatch.setattr(legacy_office.subprocess, "run", run_count)
    first = legacy_office.convert_legacy_office(
        src, tmp_path / "converted", soffice_bin=str(exe)
    )
    second = legacy_office.convert_legacy_office(
        src, tmp_path / "converted", soffice_bin=str(exe)
    )
    assert first.path is not None and second.path == first.path
    assert second.cached is True
    assert calls["n"] == 1
    digest = hashlib.sha256(b"stable-content").hexdigest()
    assert first.path.parent.name == digest[:16]
    assert first.path.name == "plan.docx"


def test_index_inputs_convert_legacy_end_to_end(tmp_path, monkeypatch) -> None:
    pytest.importorskip("docx")
    init_project(tmp_path, name="旧版转换测试")
    # 种子 docx 字节作为“转换产物”内容：伪造转换直接产出可解析的 docx。
    seed_bytes = _make_docx_bytes(tmp_path)
    src = tmp_path / "input" / "legacy.doc"
    src.write_bytes(b"OLD-BINARY-DOC")
    before = src.read_bytes()

    def run_real_docx(cmd, **kwargs):
        convert_to = cmd[cmd.index("--convert-to") + 1]
        outdir = Path(cmd[cmd.index("--outdir") + 1])
        src_path = Path(cmd[-1])
        outdir.mkdir(parents=True, exist_ok=True)
        (outdir / f"{src_path.stem}.{convert_to}").write_bytes(seed_bytes)

        class Proc:
            returncode = 0
            stdout = ""
            stderr = ""

        return Proc()

    monkeypatch.setattr(legacy_office.subprocess, "run", run_real_docx)
    monkeypatch.setattr(legacy_office, "find_soffice", lambda: "fake-soffice")

    summary = index_inputs(tmp_path, convert_legacy=True)
    by_path = {item["path"]: item for item in summary["sources"]}
    entry = by_path["input/legacy.doc"]
    assert entry["status"] == "text_layer"
    assert entry["converted_from"] == ".doc"
    assert entry["converter"] == "libreoffice"
    assert entry["converted_path"] and entry["converted_path"].endswith(".docx")
    assert (tmp_path / entry["converted_path"]).is_file()
    assert entry["text_chars"] > 0
    # 原文件只读不改动
    assert src.read_bytes() == before

    sources = json.loads((tmp_path / "data" / "sources.json").read_text(encoding="utf-8"))
    rec = next(s for s in sources if s["path"] == "input/legacy.doc")
    assert rec["status"] == "registered"
    assert rec["converted_from"] == ".doc"
    assert rec["converter"] == "libreoffice"


def test_index_inputs_without_convert_flag_unsupported(tmp_path) -> None:
    init_project(tmp_path, name="旧版默认降级")
    src = tmp_path / "input" / "legacy.doc"
    src.write_bytes(b"OLD-BINARY-DOC")
    summary = index_inputs(tmp_path)
    entry = summary["sources"][0]
    assert entry["status"] == "unsupported"
    assert "converted_from" not in entry


def test_index_inputs_convert_failure_stays_unsupported(tmp_path, monkeypatch) -> None:
    init_project(tmp_path, name="旧版转换失败")
    src = tmp_path / "input" / "legacy.doc"
    src.write_bytes(b"OLD-BINARY-DOC")
    monkeypatch.setattr(legacy_office, "find_soffice", lambda: None)
    summary = index_inputs(tmp_path, convert_legacy=True)
    entry = summary["sources"][0]
    assert entry["status"] == "unsupported"
    assert "converted_from" not in entry
    assert any("LibreOffice" in note for note in entry["notes"])


def test_sheets_reads_converted_xlsx(tmp_path, monkeypatch) -> None:
    pytest.importorskip("openpyxl")
    import openpyxl

    init_project(tmp_path, name="转换表抽取测试")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "清单"
    ws.append(["编码", "名称", "数量"])
    ws.append(["0301", "冷冻水管道", 120.5])
    seed = tmp_path / "seed.xlsx"
    wb.save(seed)
    seed_bytes = seed.read_bytes()

    src = tmp_path / "input" / "boq.xls"
    src.write_bytes(b"OLD-BINARY-XLS")

    def run_real_xlsx(cmd, **kwargs):
        convert_to = cmd[cmd.index("--convert-to") + 1]
        outdir = Path(cmd[cmd.index("--outdir") + 1])
        src_path = Path(cmd[-1])
        outdir.mkdir(parents=True, exist_ok=True)
        (outdir / f"{src_path.stem}.{convert_to}").write_bytes(seed_bytes)

        class Proc:
            returncode = 0
            stdout = ""
            stderr = ""

        return Proc()

    monkeypatch.setattr(legacy_office.subprocess, "run", run_real_xlsx)
    monkeypatch.setattr(legacy_office, "find_soffice", lambda: "fake-soffice")

    summary = index_inputs(tmp_path, convert_legacy=True)
    entry = summary["sources"][0]
    assert entry["status"] == "text_layer"
    assert entry["converted_from"] == ".xls"

    report = extract_sheets(tmp_path)
    assert report["summary"]["sources"] == 1
    assert report["summary"]["sheets"] == 1
    assert report["sources"][0]["converted_from"] == ".xls"
    assert report["sources"][0]["errors"] == []


def test_cli_ingest_convert_legacy_flag(tmp_path, monkeypatch, capsys) -> None:
    pytest.importorskip("docx")
    project = tmp_path / "proj"
    init_project(project, name="CLI转换测试")
    seed_bytes = _make_docx_bytes(tmp_path)
    (project / "input" / "legacy.doc").write_bytes(b"OLD-BINARY-DOC")

    def run_real_docx(cmd, **kwargs):
        convert_to = cmd[cmd.index("--convert-to") + 1]
        outdir = Path(cmd[cmd.index("--outdir") + 1])
        src_path = Path(cmd[-1])
        outdir.mkdir(parents=True, exist_ok=True)
        (outdir / f"{src_path.stem}.{convert_to}").write_bytes(seed_bytes)

        class Proc:
            returncode = 0
            stdout = ""
            stderr = ""

        return Proc()

    monkeypatch.setattr(legacy_office.subprocess, "run", run_real_docx)
    monkeypatch.setattr(legacy_office, "find_soffice", lambda: "fake-soffice")

    code = main(
        ["ingest", "--project", str(project), "--convert-legacy", "--json"]
    )
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert code == 0
    assert payload["files"] == 1
    entry = payload["sources"][0]
    assert entry["converted_from"] == ".doc"


def test_doctor_reports_soffice_check() -> None:
    report = run_doctor()
    checks = {c["name"]: c for c in report["checks"]}
    assert "optional:legacy_office:soffice" in checks
    check = checks["optional:legacy_office:soffice"]
    assert check["status"] in ("ok", "warn")
    assert check["required"] is False
    if check["status"] == "warn":
        assert "LibreOffice" in check["detail"]
