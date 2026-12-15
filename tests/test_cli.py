"""CLI 行为测试：doctor / init / status / validate。"""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
from pathlib import Path

from tenderblueprint.cli import _minimal_smoke_pdf, main, run_doctor


def run_json(capsys, argv: list[str]) -> tuple[int, dict]:
    code = main(argv)
    out = capsys.readouterr().out
    return code, json.loads(out)


def test_doctor_json(capsys) -> None:
    code, report = run_json(capsys, ["doctor", "--json"])
    assert report["tenderblueprint_version"]
    names = {c["name"] for c in report["checks"]}
    assert {"python", "typst", "fonts", "jsonschema"} <= names
    assert "optional:pdftotext:bbox" in names
    if shutil.which("typst"):
        assert code == 0
        assert report["status"] in ("ok", "warn")


def _write_fake_pdftotext(
    bindir: Path, *, version: str, mode: str
) -> Path:
    """在 bindir 写假 pdftotext；mode=poppler 输出词框，xpdf 不输出 <word>。"""
    if sys.platform.startswith("win"):
        script = bindir / "pdftotext.bat"
        if mode == "poppler":
            bbox_lines = [
                ' echo ^<page width="612.000000" height="792.000000"^>',
                ' echo ^<word xMin="72.000000" yMin="60.000000" xMax="150.000000" yMax="84.000000"^>Doctor^</word^>',
                ' echo ^<word xMin="160.000000" yMin="60.000000" xMax="220.000000" yMax="84.000000"^>Smoke^</word^>',
                ' echo ^</page^>',
            ]
            bbox_exit = "exit /b 0"
        else:  # xpdf 式：-bbox 不产出 <word>
            bbox_lines = [' echo Doctor Smoke']
            bbox_exit = "exit /b 1"
        lines = [
            "@echo off",
            'if "%~1"=="-v" (',
            f" echo {version} 1>&2",
            " exit /b 0",
            ")",
            'if "%~1"=="-bbox" (',
            ' echo ^<?xml version="1.0" encoding="UTF-8"?^>',
            ' echo ^<html xmlns="http://www.w3.org/1999/xhtml"^>',
            ' echo ^<body^>',
            ' echo ^<doc^>',
            *bbox_lines,
            ' echo ^</doc^>',
            ' echo ^</body^>',
            ' echo ^</html^>',
            f" {bbox_exit}",
            ")",
            "exit /b 0",
        ]
        script.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
        return script
    script = bindir / "pdftotext"
    if mode == "poppler":
        bbox_body = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml">\n<body>\n<doc>\n'
            '<page width="612.000000" height="792.000000">\n'
            '<word xMin="72.000000" yMin="60.000000" xMax="150.000000" yMax="84.000000">Doctor</word>\n'
            '<word xMin="160.000000" yMin="60.000000" xMax="220.000000" yMax="84.000000">Smoke</word>\n'
            "</page>\n</doc>\n</body>\n</html>\n"
        )
        bbox_exit = "exit 0"
    else:
        bbox_body = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml">\n<body>\n<doc>\n'
            "Doctor Smoke\n</doc>\n</body>\n</html>\n"
        )
        bbox_exit = "exit 1"
    script.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-v" ]; then\n'
        f'  echo "{version}" >&2\n  exit 0\nfi\n'
        'if [ "$1" = "-bbox" ]; then\n'
        f"  cat <<'EOF'\n{bbox_body}EOF\n  {bbox_exit}\nfi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def _get_pdftotext_check(bindir: Path, **kwargs) -> dict:
    _write_fake_pdftotext(bindir, **kwargs)
    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = str(bindir) + os.pathsep + old_path
    try:
        report = run_doctor()
    finally:
        os.environ["PATH"] = old_path
    return next(c for c in report["checks"] if c["name"] == "optional:pdftotext:bbox")


def test_doctor_pdftotext_poppler_bbox_ok(tmp_path) -> None:
    check = _get_pdftotext_check(
        tmp_path, version="pdftotext version 26.09.0", mode="poppler"
    )
    assert check["status"] == "ok"
    assert check["version"] == "pdftotext version 26.09.0"
    assert check["word_count"] == 2
    assert [w["text"] for w in check["bbox_words"]] == ["Doctor", "Smoke"]
    assert check["bbox_words"][0]["xMin"] == 72.0
    assert check["bbox_words"][0]["yMax"] == 84.0


def test_doctor_pdftotext_xpdf_bbox_warn(tmp_path) -> None:
    check = _get_pdftotext_check(
        tmp_path, version="pdftotext version 4.06", mode="xpdf"
    )
    assert check["status"] == "warn"
    assert check["version"] == "pdftotext version 4.06"
    assert check["word_count"] == 0
    assert check["bbox_words"] == []
    assert "未产生词框" in check["detail"]
    assert "docs/compatibility.md" in check["detail"]
    # S60.1：Xpdf 无词框时 pdfplumber 兜底可用则 detail 标注 fallback；
    # 兜底不可用时仍须明示排版词框检查不可用。
    import importlib.util

    if importlib.util.find_spec("pdfplumber") is not None:
        assert "fallback=pdfplumber" in check["detail"]
        assert check.get("fallback") == "pdfplumber"
    else:
        assert "排版词框检查不可用" in check["detail"]


def test_minimal_smoke_pdf_pypdf_reads_one_page() -> None:
    import io

    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(_minimal_smoke_pdf()))
    assert len(reader.pages) == 1


def test_doctor_pdftotext_missing_warn(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    report = run_doctor()
    check = next(
        c for c in report["checks"] if c["name"] == "optional:pdftotext:bbox"
    )
    assert check["status"] == "warn"
    assert check["version"] is None
    assert check["word_count"] == 0
    # S60.1：pdftotext 缺失但 pdfplumber 可用时 detail 须标注兜底路径；
    # 双后端均缺失才断言不可用（fail-closed 口径不变）。
    import importlib.util

    if importlib.util.find_spec("pdfplumber") is not None:
        assert "fallback=pdfplumber" in check["detail"]
    else:
        assert "排版词框检查不可用" in check["detail"]



def test_init_status_validate_roundtrip(tmp_path, capsys) -> None:
    code, result = run_json(
        capsys,
        ["init", "--project", str(tmp_path / "proj"), "--name", "示例标书", "--json"],
    )
    assert code == 0
    assert result["ok"]

    code, summary = run_json(
        capsys, ["status", "--project", str(tmp_path / "proj"), "--json"]
    )
    assert code == 0
    assert summary["name"] == "示例标书"

    code, report = run_json(
        capsys, ["validate", "--project", str(tmp_path / "proj"), "--json"]
    )
    assert code == 0
    assert report["valid"]


def test_duplicate_init_reports_error(tmp_path, capsys) -> None:
    assert main(["init", "--project", str(tmp_path)]) == 0
    capsys.readouterr()
    code, payload = run_json(capsys, ["init", "--project", str(tmp_path), "--json"])
    assert code == 1
    assert payload["code"] == "project_exists"


def test_validate_failure_exit_code(tmp_path, capsys) -> None:
    assert main(["init", "--project", str(tmp_path)]) == 0
    capsys.readouterr()
    state_path = tmp_path / "project-state.json"
    data = json.loads(state_path.read_text(encoding="utf-8"))
    data["status"] = "not_a_status"
    state_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    code, report = run_json(
        capsys, ["validate", "--project", str(tmp_path), "--json"]
    )
    assert code == 1
    assert not report["valid"]
    assert any(e["code"] == "state_schema" for e in report["errors"])


def test_missing_project_status_errors(tmp_path, capsys) -> None:
    code = main(["status", "--project", str(tmp_path / "missing"), "--json"])
    assert code == 1


def test_ingest_command(tmp_path, capsys) -> None:
    project = tmp_path / "proj"
    assert main(["init", "--project", str(project)]) == 0
    capsys.readouterr()
    (project / "input" / "notes.txt").write_text("招标文件要点", encoding="utf-8")
    code, summary = run_json(capsys, ["ingest", "--project", str(project), "--json"])
    assert code == 0
    assert summary["files"] == 1
    assert summary["by_type"]["txt"] == 1
