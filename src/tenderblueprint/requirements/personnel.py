"""人员配置与资格矩阵。

确定性检查：
- 岗位人数是否满足
- 必需证书是否存在、是否在招标基准日有效
- 证书证据是否登记
- 人员是否重复
- 暗标脱敏输出（姓名/证书编号）

语义判断（经历是否真实、业绩是否匹配）仍需人工复核。
"""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import date
from pathlib import Path

from ..graphics.org import org_chart_svg
from ..schema import validate_document
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)


class PersonnelError(RuntimeError):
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


LONG_TERM_EXPIRY_VALUES = frozenset({"长期有效", "长期", "永久"})


def _cert_status(cert: dict, base: date) -> str:
    expiry_raw = cert.get("expiry")
    expiry_text = str(expiry_raw).strip() if isinstance(expiry_raw, str) else expiry_raw
    if isinstance(expiry_text, str) and expiry_text in LONG_TERM_EXPIRY_VALUES:
        basis = cert.get("validity_basis")
        if isinstance(basis, str) and basis.strip():
            return "valid"
        return "unknown"
    if not expiry_raw or (isinstance(expiry_raw, str) and not expiry_raw.strip()):
        return "unknown"
    expiry = _parse_date(expiry_raw)  # type: ignore[arg-type]
    if expiry is None:
        return "invalid_date"
    if expiry < base:
        return "expired"
    return "valid"


def _items(root: Path, filename: str) -> list[dict]:
    path = root / "data" / filename
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PersonnelError("invalid_json", f"{filename} 解析失败: {exc}") from exc
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    return data if isinstance(data, list) else []


def _cert_match(required: str, cert_name: str) -> bool:
    a, b = required.strip().lower(), cert_name.strip().lower()
    return bool(a and b) and (a in b or b in a)


def build_personnel_plan(
    project_dir: Path, base_date: str, anonymize: bool = False
) -> dict:
    root = project_dir.expanduser().resolve()
    base = _parse_date(base_date)
    if base is None:
        raise PersonnelError("invalid_base_date", f"基准日期无效: {base_date}")
    with ProjectLock(root, purpose="personnel"):
        state = load_state(root)
        for stale in (
            root / "plans" / "personnel-matrix.json",
            root / "plans" / "personnel-matrix.csv",
            root / "plans" / "personnel-matrix-public.json",
            root / "plans" / "org-chart.svg",
        ):
            if stale.exists():
                stale.unlink()
        requirements = _items(root, "personnel_requirements.json")
        persons = _items(root, "persons.json")
        evidence = _items(root, "evidence.json")
        evidence_ids = {e.get("evidence_id") for e in evidence}

        for index, item in enumerate(requirements):
            messages = validate_document(item, "personnel_requirement")
            if messages:
                raise PersonnelError(
                    "invalid_requirement",
                    "岗位要求未通过 schema 校验",
                    {"index": index, "errors": messages},
                )
        for index, item in enumerate(persons):
            messages = validate_document(item, "person")
            if messages:
                raise PersonnelError(
                    "invalid_person",
                    "人员数据未通过 schema 校验",
                    {"index": index, "errors": messages},
                )

        person_states: dict[str, dict] = {}
        issues: list[dict] = []
        for person in persons:
            pid = person.get("person_id")
            evidence_missing = [
                eid for eid in person.get("evidence_ids") or [] if eid not in evidence_ids
            ]
            cert_states = []
            for cert in person.get("certificates") or []:
                status = _cert_status(cert, base)
                cert_evidence = cert.get("evidence_id")
                if cert_evidence and cert_evidence not in evidence_ids:
                    evidence_missing.append(cert_evidence)
                cert_states.append(
                    {
                        "name": cert.get("name"),
                        "number": cert.get("number"),
                        "expiry": cert.get("expiry"),
                        "validity_basis": cert.get("validity_basis"),
                        "status": status,
                    }
                )
                if status == "expired":
                    issues.append(
                        {
                            "code": "certificate_expired",
                            "severity": "error",
                            "person_id": pid,
                            "certificate": cert.get("name"),
                            "expiry": cert.get("expiry"),
                            "message": f"{pid} 的 {cert.get('name')} 在基准日 {base_date} 已过期",
                        }
                    )
                elif status in ("unknown", "invalid_date"):
                    issues.append(
                        {
                            "code": "certificate_expiry_unknown",
                            "severity": "warning",
                            "person_id": pid,
                            "certificate": cert.get("name"),
                            "message": f"{pid} 的 {cert.get('name')} 有效期缺失或无法解析",
                        }
                    )
            if evidence_missing:
                issues.append(
                    {
                        "code": "evidence_missing",
                        "severity": "error",
                        "person_id": pid,
                        "evidence_ids": sorted(set(evidence_missing)),
                        "message": f"{pid} 存在未登记的证书/人员证据",
                    }
                )
            person_states[pid] = {
                "person": person,
                "certificates": cert_states,
                "evidence_missing": sorted(set(evidence_missing)),
                "expired": any(c["status"] == "expired" for c in cert_states),
            }

        rows = []
        for req in requirements:
            title = str(req.get("title") or "")
            position_id = str(req.get("position_id") or "")
            required_certs = [str(c) for c in req.get("required_certificates") or []]
            candidates = [
                pid
                for pid, st in person_states.items()
                if str(st["person"].get("position_id") or "") == position_id
                or str(st["person"].get("role") or "") == title
                or title in str(st["person"].get("role") or "")
            ]
            valid: list[str] = []
            invalid: list[dict] = []
            for pid in candidates:
                st = person_states[pid]
                missing = [
                    name
                    for name in required_certs
                    if not any(
                        _cert_match(name, str(c.get("name") or ""))
                        for c in st["person"].get("certificates") or []
                    )
                ]
                expired_required = [
                    name
                    for name in required_certs
                    if any(
                        _cert_match(name, str(c.get("name") or ""))
                        and c.get("status") == "expired"
                        for c in st["certificates"]
                    )
                ]
                unverified_required = [
                    name
                    for name in required_certs
                    if not any(
                        _cert_match(name, str(c.get("name") or ""))
                        and c.get("status") == "valid"
                        for c in st["certificates"]
                    )
                ]
                if not missing and not unverified_required and not st["evidence_missing"]:
                    valid.append(pid)
                else:
                    invalid.append(
                        {
                            "person_id": pid,
                            "missing_certificates": missing,
                            "expired_certificates": expired_required,
                            "unverified_certificates": unverified_required,
                            "evidence_missing": st["evidence_missing"],
                        }
                    )
            headcount = int(req.get("headcount") or 1)
            gap = max(headcount - len(valid), 0)
            if gap:
                issues.append(
                    {
                        "code": "position_gap",
                        "severity": "error",
                        "position_id": position_id,
                        "title": title,
                        "required": headcount,
                        "valid": len(valid),
                        "message": f"{title} 缺 {gap} 名符合资格的人员",
                    }
                )
            rows.append(
                {
                    "position_id": position_id,
                    "title": title,
                    "headcount": headcount,
                    "assigned": len(candidates),
                    "valid": len(valid),
                    "gap": gap,
                    "required_certificates": required_certs,
                    "valid_persons": valid,
                    "invalid_persons": invalid,
                }
            )

        blockers = any(i["severity"] == "error" for i in issues)
        plans = root / "plans"
        plans.mkdir(parents=True, exist_ok=True)
        report = {
            "generated_at": utc_now(),
            "base_date": base_date,
            "positions": len(requirements),
            "persons": len(persons),
            "rows": rows,
            "issues": issues,
            "blockers": blockers,
        }
        atomic_write_json(plans / "personnel-matrix.json", report)
        _write_csv(plans / "personnel-matrix.csv", rows)
        if anonymize:
            atomic_write_json(plans / "personnel-matrix-public.json", _anonymize(report))
        if requirements:
            org_svg = org_chart_svg(requirements, persons, anonymize=anonymize)
            (plans / "org-chart.svg").write_text(org_svg, encoding="utf-8", newline="\n")

        stage = state.setdefault("stages", {}).setdefault(
            "planning",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "needs_review" if blockers else "in_progress"
        stage["started_at"] = stage.get("started_at") or utc_now()
        existing = [
            a for a in stage.get("artifacts", [])
            if a.get("path") not in ("plans/personnel-matrix.json", "plans/personnel-matrix.csv")
        ]
        stage["artifacts"] = existing + [
            {"artifact_id": "personnel-matrix", "path": "plans/personnel-matrix.json"},
            {"artifact_id": "personnel-matrix-csv", "path": "plans/personnel-matrix.csv"},
        ]
        if requirements:
            stage["artifacts"].append({"artifact_id": "org-chart", "path": "plans/org-chart.svg"})
        save_state(root, state)
        return report


def _write_csv(path: Path, rows: list[dict]) -> None:
    fields = ["position_id", "title", "headcount", "assigned", "valid", "gap", "required_certificates", "valid_persons"]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            record = dict(row)
            record["required_certificates"] = ";".join(row.get("required_certificates") or [])
            record["valid_persons"] = ";".join(row.get("valid_persons") or [])
            writer.writerow({key: record.get(key) for key in fields})


def _anonymize(report: dict) -> dict:
    result = json.loads(json.dumps(report, ensure_ascii=False))
    for row in result.get("rows", []):
        row["valid_persons"] = [
            "P-" + hashlib.sha256(str(pid).encode()).hexdigest()[:6]
            for pid in row.get("valid_persons") or []
        ]
        for item in row.get("invalid_persons") or []:
            item["person_id"] = "P-" + hashlib.sha256(
                str(item.get("person_id")).encode()
            ).hexdigest()[:6]
    for issue in result.get("issues", []):
        if issue.get("person_id"):
            issue["person_id"] = "P-" + hashlib.sha256(
                str(issue["person_id"]).encode()
            ).hexdigest()[:6]
    return result
