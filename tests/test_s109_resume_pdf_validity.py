"""S109：从 resume CLI 验收普通与匿名 PDF 的长期证书状态。

仅本地合成数据，经 `tenderblueprint.cli.main` 真实编译 Typst，
逐页/逐证核对普通版与公开脱敏版的证书名称、有效期、状态及脱敏边界。
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from tenderblueprint.cli import main
from tenderblueprint.workflow.state import init_project

needs_typst = pytest.mark.skipif(shutil.which("typst") is None, reason="需要 typst")

BASE_DATE = "2026-12-31"
PROJECT_NAME = "合成项目原名S109-XQZ"
PERSON_NAME = "张三合成S109"
PERMANENT_NAME = "一级建造师"
PERMANENT_NUMBER = "CERT-S109-PERM-9001"
PERMANENT_BASIS = "合成依据：发证规定永久有效S109"
PERMANENT_STATUS = "有效"
LONG_NAME = "注册安全工程师"
LONG_NUMBER = "CERT-S109-LONG-7002"
LONG_STATUS = "长期有效依据未提供"
EVIDENCE_ID = "EV-S109-SECRET-7731"
WORK_PROJECT = "某医院机电安装工程S109"


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _make_project(root: Path) -> Path:
    init_project(root, name=PROJECT_NAME)
    _write_json(
        root / "data" / "evidence.json",
        [{"evidence_id": EVIDENCE_ID, "source_id": "src-s109", "locator": {"page": 1}}],
    )
    _write_json(
        root / "data" / "persons.json",
        [
            {
                "person_id": "p-s109",
                "name": PERSON_NAME,
                "role": "项目经理",
                "professional_title": "高级工程师",
                "education": "本科",
                "major": "建筑环境与设备工程",
                "years_experience": 15,
                "registration_category": "一级建造师（机电）",
                "availability": "中标后 7 日内到岗",
                "certificates": [
                    {
                        "name": PERMANENT_NAME,
                        "number": PERMANENT_NUMBER,
                        "expiry": "永久",
                        "validity_basis": PERMANENT_BASIS,
                        "evidence_id": EVIDENCE_ID,
                    },
                    {
                        "name": LONG_NAME,
                        "number": LONG_NUMBER,
                        "expiry": "长期",
                        "evidence_id": EVIDENCE_ID,
                    },
                ],
                "work_history": [
                    {
                        "project": WORK_PROJECT,
                        "role": "项目经理",
                        "period": "2020-2023",
                        "description": "负责机电安装与调试",
                    }
                ],
                "performance": [
                    {"name": WORK_PROJECT, "role": "项目经理", "period": "2020-2023"}
                ],
                "evidence_ids": [EVIDENCE_ID],
            }
        ],
    )
    return root


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _compact(text: str) -> str:
    """去除全部空白，用于姓名/脱敏标记比对（允许 pypdf 换行或插空差异）。"""
    return re.sub(r"\s+", "", text)


def _run_resume_cli(project: Path, capsys, extra: list[str]) -> tuple[int, dict]:
    argv = [
        "resume",
        "--project",
        str(project),
        "--base-date",
        BASE_DATE,
        "--json",
        *extra,
    ]
    rc = main(argv)
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    return rc, payload


def _extract_pages(pdf_path: Path) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    return [page.extract_text() or "" for page in reader.pages]


def _certificate_table_rows(pages: list[str]) -> list[str]:
    """只取“执业资格与证书”表的逐行内容，避免命中表头或其他段落。"""
    rows: list[str] = []
    in_table = False
    for page_text in pages:
        for raw_line in page_text.splitlines():
            line = _normalize(raw_line)
            if not line:
                continue
            if line == "执业资格与证书":
                in_table = True
                continue
            if not in_table:
                continue
            if line.startswith("序号 "):
                continue
            if re.match(r"^\d+\s+", line):
                rows.append(line)
                continue
            if rows:
                return rows
    return rows


@needs_typst
def test_s109_cli_resume_pdf_validity_regular_and_public(tmp_path, capsys) -> None:
    project = _make_project(tmp_path)

    # 普通版：真实编译 PDF，核对原编号及逐证状态。
    rc_regular, regular_report = _run_resume_cli(project, capsys, [])
    assert rc_regular == 0
    assert regular_report["anonymize"] is False
    assert regular_report["count"] == 1
    regular_entry = regular_report["files"][0]
    regular_pdf = project / regular_entry["pdf"]
    assert regular_entry["pdf"].replace("\\", "/").startswith("plans/resumes/")
    assert regular_pdf.is_file()

    regular_pages = _extract_pages(regular_pdf)
    assert len(regular_pages) >= 1
    regular_rows = _certificate_table_rows(regular_pages)
    assert regular_rows == [
        f"1 {PERMANENT_NAME} {PERMANENT_NUMBER} 永久 {PERMANENT_STATUS}",
        f"2 {LONG_NAME} {LONG_NUMBER} 长期 {LONG_STATUS}",
    ]
    regular_text = _normalize(" ".join(regular_pages))
    assert _compact(PERSON_NAME) in _compact(regular_text)

    # 公开版：经 CLI --anonymize 真实编译 PDF，核对逐证状态与逐页脱敏边界。
    rc_public, public_report = _run_resume_cli(project, capsys, ["--anonymize"])
    assert rc_public == 0
    assert public_report["anonymize"] is True
    assert public_report["count"] == 1
    public_entry = public_report["files"][0]
    public_pdf = project / public_entry["pdf"]
    assert public_entry["pdf"].replace("\\", "/").startswith("deliverables/public/personnel/")
    assert public_pdf.is_file()
    assert public_pdf.resolve() != regular_pdf.resolve()
    assert public_entry["person_id"].startswith("P-")
    assert public_entry["person_id"] != regular_entry["person_id"]

    public_pages = _extract_pages(public_pdf)
    assert len(public_pages) >= 1
    public_rows = _certificate_table_rows(public_pages)
    assert public_rows == [
        f"1 {PERMANENT_NAME} 永久 {PERMANENT_STATUS}",
        f"2 {LONG_NAME} 长期 {LONG_STATUS}",
    ]

    forbidden = (
        PERSON_NAME,
        PERMANENT_NUMBER,
        LONG_NUMBER,
        PERMANENT_BASIS,
        EVIDENCE_ID,
        PROJECT_NAME,
        WORK_PROJECT,
        "证据 ID",
    )
    for page_no, page_text in enumerate(public_pages, start=1):
        compact = _compact(page_text)
        for marker in forbidden:
            assert _compact(marker) not in compact, (
                f"公开版第 {page_no} 页泄露敏感标记: {marker}"
            )
