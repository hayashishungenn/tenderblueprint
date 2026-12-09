"""人员简历生成：结构化 JSON + Typst 源文件 + PDF。

数据全部来自 persons/evidence 登记；不生成不存在的学历、证书、业绩。
过期证书、缺证据会标记；--anonymize 用于暗标预览（姓名/证书号脱敏）。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

from ..schema import validate_document
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)


class ResumeError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).replace("/", "-"))
    except ValueError:
        return None


def _items(root: Path, filename: str) -> list[dict]:
    path = root / "data" / filename
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    return data if isinstance(data, list) else []


RESUME_TYP = r'''#set page(paper: "a4", margin: (x: 2cm, y: 1.8cm))
#set text(font: ("SimSun", "Source Han Sans"), size: 10pt, lang: "zh", region: "cn")
#set par(leading: 1.3em, justify: true)
#let d = json("person.json")

#align(center)[
  #text(size: 18pt, weight: "bold")[#d.name]
  #v(4pt)
  #text(size: 11pt)[拟任岗位：#d.role]
]

#v(8pt)
#table(
  columns: (auto, 1fr, auto, 1fr),
  [职称], [#d.professional_title],
  [学历], [#d.education],
  [专业], [#d.major],
  [工作年限], [#d.years_experience],
  [注册类别], [#d.registration_category],
  [可用时间], [#d.availability],
)

#if d.certificates.len() > 0 [
  #v(6pt)
  = 执业资格与证书
  #table(
    columns: (auto, 1fr, 1fr, auto, auto),
    table.header([序号], [证书名称], [证书编号], [有效期], [状态]),
    ..d.certificates.enumerate().map(((i, c)) => ([#(i + 1)], [#c.name], [#c.number], [#c.expiry], [#c.status])).flatten(),
  )
]

#if d.work_history.len() > 0 [
  #v(6pt)
  = 主要工作经历
  #table(
    columns: (1.2fr, 1fr, auto, 1fr),
    table.header([项目], [岗位], [时间], [说明]),
    ..d.work_history.map(w => ([#w.project], [#w.role], [#w.period], [#w.description])).flatten(),
  )
]

#if d.performance.len() > 0 [
  #v(6pt)
  = 业绩索引
  #table(
    columns: (1fr, auto, auto),
    table.header([业绩名称], [担任角色], [时间]),
    ..d.performance.map(p => ([#p.name], [#p.role], [#p.period])).flatten(),
  )
]

#v(6pt)
= 证明材料
#text(size: 9pt)[证据 ID：#d.evidence_ids.join("、")]
#v(4pt)
#text(size: 8.5pt, fill: rgb("#666666"))[本简历由 TenderBlueprint 根据已登记数据生成；未登记的学历、证书、业绩不得补写。]
'''


def build_resumes(
    project_dir: Path,
    base_date: str,
    anonymize: bool = False,
    compile_pdf: bool = True,
) -> dict:
    root = project_dir.expanduser().resolve()
    base = _parse_date(base_date)
    if base is None:
        raise ResumeError("invalid_base_date", f"基准日期无效: {base_date}")
    typst = shutil.which("typst")
    if compile_pdf and not typst:
        raise ResumeError("typst_missing", "未找到 typst，无法生成简历 PDF")
    with ProjectLock(root, purpose="resume"):
        state = load_state(root)
        persons = _items(root, "persons.json")
        evidence = _items(root, "evidence.json")
        evidence_ids = {e.get("evidence_id") for e in evidence}
        for index, person in enumerate(persons):
            messages = validate_document(person, "person")
            if messages:
                raise ResumeError(
                    "invalid_person",
                    "人员数据未通过 schema 校验",
                    {"index": index, "errors": messages},
                )
        output_dir = root / "plans" / "resumes"
        output_dir.mkdir(parents=True, exist_ok=True)
        issues: list[dict] = []
        files: list[dict] = []
        for person in persons:
            pid = str(person.get("person_id"))
            cert_rows = []
            for cert in person.get("certificates") or []:
                expiry = _parse_date(cert.get("expiry"))
                if not cert.get("expiry"):
                    status = "unknown"
                elif expiry is None:
                    status = "invalid_date"
                elif expiry < base:
                    status = "expired"
                else:
                    status = "valid"
                if status == "expired":
                    issues.append(
                        {
                            "code": "certificate_expired",
                            "severity": "error",
                            "person_id": pid,
                            "certificate": cert.get("name"),
                            "message": f"{pid} 的 {cert.get('name')} 在基准日已过期",
                        }
                    )
                cert_evidence = cert.get("evidence_id")
                if cert_evidence and cert_evidence not in evidence_ids:
                    issues.append(
                        {
                            "code": "evidence_missing",
                            "severity": "error",
                            "person_id": pid,
                            "evidence_id": cert_evidence,
                            "message": f"{pid} 的证书证据未登记: {cert_evidence}",
                        }
                    )
                cert_rows.append(
                    {
                        "name": cert.get("name") or "",
                        "number": "***"
                        if anonymize
                        else (cert.get("number") or ""),
                        "expiry": cert.get("expiry") or "未提供",
                        "status": {
                            "valid": "有效",
                            "expired": "已过期",
                            "unknown": "有效期未提供",
                            "invalid_date": "日期无法解析",
                        }.get(status, status),
                    }
                )
            missing_evidence = [
                eid for eid in person.get("evidence_ids") or [] if eid not in evidence_ids
            ]
            if missing_evidence:
                issues.append(
                    {
                        "code": "evidence_missing",
                        "severity": "error",
                        "person_id": pid,
                        "evidence_ids": missing_evidence,
                        "message": f"{pid} 存在未登记的人员证据",
                    }
                )
            data = {
                "name": "***" if anonymize else person.get("name"),
                "role": person.get("role"),
                "professional_title": person.get("professional_title") or "未提供",
                "education": person.get("education") or "未提供",
                "major": person.get("major") or "未提供",
                "years_experience": person.get("years_experience", "未提供"),
                "registration_category": person.get("registration_category") or "未提供",
                "availability": person.get("availability") or "未提供",
                "certificates": cert_rows,
                "work_history": person.get("work_history") or [],
                "performance": person.get("performance") or [],
                "evidence_ids": ["***"] if anonymize else (person.get("evidence_ids") or []),
            }
            person_dir = output_dir / pid
            person_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(person_dir / "person.json", data)
            (person_dir / "resume.typ").write_text(
                RESUME_TYP, encoding="utf-8", newline="\n"
            )
            entry = {
                "person_id": pid if not anonymize else "P-" + hashlib.sha256(pid.encode()).hexdigest()[:6],
                "role": person.get("role"),
                "typ": str((person_dir / "resume.typ").relative_to(root)).replace("\\", "/"),
            }
            if compile_pdf:
                proc = subprocess.run(
                    [typst, "compile", "resume.typ", "resume.pdf"],
                    cwd=str(person_dir),
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                if proc.returncode != 0:
                    raise ResumeError(
                        "pdf_build_failed",
                        f"{pid} 简历 PDF 编译失败",
                        {"stderr": (proc.stderr or "")[:500]},
                    )
                entry["pdf"] = str(
                    (person_dir / "resume.pdf").relative_to(root)
                ).replace("\\", "/")
            files.append(entry)
        blockers = any(i["severity"] == "error" for i in issues)
        report = {
            "generated_at": utc_now(),
            "base_date": base_date,
            "anonymize": anonymize,
            "count": len(persons),
            "files": files,
            "issues": issues,
            "blockers": blockers,
        }
        atomic_write_json(output_dir / "index.json", report)

        stage = state.setdefault("stages", {}).setdefault(
            "planning",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if blockers else "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        existing = [
            a for a in stage.get("artifacts", [])
            if a.get("path") != "plans/resumes/index.json"
        ]
        stage["artifacts"] = existing + [
            {"artifact_id": "resumes", "path": "plans/resumes/index.json"}
        ]
        save_state(root, state)
        return report
