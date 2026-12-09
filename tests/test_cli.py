"""CLI 行为测试：doctor / init / status / validate。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from tenderblueprint.cli import main


def run_json(capsys, argv: list[str]) -> tuple[int, dict]:
    code = main(argv)
    out = capsys.readouterr().out
    return code, json.loads(out)


def test_doctor_json(capsys) -> None:
    code, report = run_json(capsys, ["doctor", "--json"])
    assert report["tenderblueprint_version"]
    names = {c["name"] for c in report["checks"]}
    assert {"python", "typst", "fonts", "jsonschema"} <= names
    if shutil.which("typst"):
        assert code == 0
        assert report["status"] in ("ok", "warn")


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
