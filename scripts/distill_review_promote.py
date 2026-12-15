#!/usr/bin/env python3
"""S57.2 私有库高频模块审校与显式人工晋级工具。

只读列出本机私有蒸馏待审卡（默认 %LOCALAPPDATA%\\TenderBlueprint\\distill-six，
或 --workspace 指定），按专业/分类输出待审清单；显式晋级只对人工逐条指定
的卡片写入独立台账 approved-registry.json。默认拒绝无 --reviewer 或通配符
全量自动审批；晋级只记台账，不修改原卡、不自动把草稿提升为正式可用。

子命令：
  --list-pending      只读列出待审卡（不改动原文件）
  --approve-ids ...   必须与 --reviewer、--note 同用才写台账
  --revoke-ids ...    撤销已晋级台账条目（保留审计痕迹）

退出码：0 成功，1 业务拒绝，2 参数/环境错误。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

CARD_FILES = ("专项编制卡.json", "专项方案改写.json")
S40_DIR = "s40"
S40_GROUPS = ("civil", "decor", "mep", "manage", "other")
WILDCARDS = {"*", "all", "ALL", "全部"}
REGISTRY_NAME = "approved-registry.json"


def default_workspace() -> Path:
    env = os.environ.get("TENDERBLUEPRINT_DISTILL_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local) / "TenderBlueprint" / "distill-six"
    return Path.home() / "AppData" / "Local" / "TenderBlueprint" / "distill-six"


def _load_cards(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    return [c for c in data if isinstance(c, dict)]


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _card_id(card: dict) -> str:
    title = str(card.get("title") or "").strip()
    return "draft-" + _digest(title)[:12] if title else "draft-unnamed"


def _pending_fields(card: dict) -> list[str]:
    raw = str(card.get("fields") or "")
    return [s.strip() for s in raw.replace("，", "、").split("、") if s.strip()]


def _risk_flags(card: dict) -> list[str]:
    flags: list[str] = []
    if card.get("allow_auto_insert") is not False:
        flags.append("allow_auto_insert 未禁用（须为 False）")
    if not str(card.get("avoid") or "").strip():
        flags.append("缺复核提醒（avoid 为空）")
    if not _pending_fields(card):
        flags.append("缺待核字段（fields 为空）")
    for key in ("steps", "checks", "exceptions", "figure"):
        if card.get(key) is not None and not str(card.get(key) or "").strip():
            flags.append(f"扩展字段 {key} 为空")
    return flags


def list_pending(workspace: Path) -> dict:
    """只读汇总待审卡（不写任何文件）。"""
    workspace = workspace.expanduser()
    sources: list[tuple[Path, str]] = []
    for name in CARD_FILES:
        p = workspace / name
        if p.is_file():
            sources.append((p, name))
    s40 = workspace / S40_DIR
    if s40.is_dir():
        for group in S40_GROUPS:
            p = s40 / f"{group}.json"
            if p.is_file():
                sources.append((p, f"s40/{group}.json"))

    items: list[dict] = []
    missing_files: list[str] = []
    for path, rel in sources:
        cards = _load_cards(path)
        if not cards:
            missing_files.append(rel)
            continue
        for card in cards:
            status = str(card.get("status") or "")
            if status != "pending_review":
                continue
            fields = _pending_fields(card)
            refs = card.get("refs") if isinstance(card.get("refs"), list) else []
            items.append({
                "id": _card_id(card),
                "title": str(card.get("title") or ""),
                "topic": str(card.get("topic") or ""),
                "source_file": rel,
                "status": status,
                "allow_auto_insert": card.get("allow_auto_insert") is True,
                "source_count": len(refs),
                "pending_param_count": len(fields),
                "pending_params": fields,
                "has_risk_hint": bool(_risk_flags(card)),
                "risk_hints": _risk_flags(card),
            })
    items.sort(key=lambda x: (x["source_file"], x["title"]))
    return {
        "format": "tenderblueprint-distill-pending-review",
        "format_version": "1.0",
        "workspace": str(workspace),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "read_only": True,
        "count": len(items),
        "items": items,
        "missing_files": missing_files,
        "note": "清单由只读扫描生成，不改动原卡；晋级须显式逐条审批并留台账。",
    }


def _registry_path(workspace: Path) -> Path:
    return workspace.expanduser() / REGISTRY_NAME


def _load_registry(workspace: Path) -> dict:
    path = _registry_path(workspace)
    if not path.is_file():
        return {"format": "tenderblueprint-distill-approved-registry", "format_version": "1.0", "entries": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"format": "tenderblueprint-distill-approved-registry", "format_version": "1.0", "entries": []}
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        return {"format": "tenderblueprint-distill-approved-registry", "format_version": "1.0", "entries": []}
    return data


def _save_registry(workspace: Path, registry: dict) -> Path:
    path = _registry_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def approve_ids(
    workspace: Path,
    ids: list[str],
    reviewer: str,
    note: str,
) -> dict:
    """显式人工晋级：仅对逐条指定的 id 写台账。拒绝通配、空审人、未知 id。"""
    if not ids:
        raise ValueError("未指定要晋级的卡片 id（必须显式列出，禁止全量自动审批）")
    if any(i.strip() in WILDCARDS for i in ids):
        raise ValueError("拒绝通配符全量审批（* / all / 全部）：必须逐条显式指定 id")
    reviewer = (reviewer or "").strip()
    if not reviewer:
        raise ValueError("必须提供 --reviewer（人工审校人），禁止无审人晋级")
    note = (note or "").strip()
    if not note:
        raise ValueError("必须提供 --note（审批理由），禁止无理由晋级")

    pending = list_pending(workspace)
    knows = {item["id"]: item for item in pending["items"]}
    unknown = [i for i in ids if i not in knows]
    if unknown:
        raise ValueError(f"待审清单中不存在以下 id: {', '.join(sorted(unknown))}")

    registry = _load_registry(workspace)
    by_id = {e.get("id"): e for e in registry["entries"]}
    now = datetime.now(timezone.utc).isoformat()
    approved: list[str] = []
    skipped: list[str] = []
    for cid in ids:
        if cid in by_id:
            skipped.append(cid)
            continue
        item = knows[cid]
        entry = {
            "id": cid,
            "title": item["title"],
            "source_file": item["source_file"],
            "reviewer": reviewer,
            "note": note,
            "approved_at": now,
            "revoked": False,
            "revoked_at": None,
            "revoke_note": "",
            "status": "approved",
        }
        registry["entries"].append(entry)
        by_id[cid] = entry
        approved.append(cid)
    registry["updated_at"] = now
    _save_registry(workspace, registry)
    return {
        "ok": True,
        "approved": approved,
        "skipped_already_approved": skipped,
        "registry": str(_registry_path(workspace)),
        "approved_count": sum(1 for e in registry["entries"] if not e.get("revoked")),
    }


def revoke_ids(workspace: Path, ids: list[str], reviewer: str, note: str) -> dict:
    """撤销已晋级条目：台账标记 revoked 并保留痕迹，已撤销不计入 approved。"""
    if not ids:
        raise ValueError("未指定要撤销的 id")
    if any(i.strip() in WILDCARDS for i in ids):
        raise ValueError("拒绝通配符撤销：必须逐条显式指定 id")
    reviewer = (reviewer or "").strip()
    if not reviewer:
        raise ValueError("必须提供 --reviewer（撤销人）")
    registry = _load_registry(workspace)
    by_id = {e.get("id"): e for e in registry["entries"]}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise ValueError(f"台账中不存在以下 id: {', '.join(sorted(missing))}")
    now = datetime.now(timezone.utc).isoformat()
    revoked: list[str] = []
    for cid in ids:
        entry = by_id[cid]
        entry["revoked"] = True
        entry["revoked_at"] = now
        entry["revoke_note"] = (note or "").strip()
        entry["revoked_by"] = reviewer
        revoked.append(cid)
    registry["updated_at"] = now
    _save_registry(workspace, registry)
    return {
        "ok": True,
        "revoked": revoked,
        "registry": str(_registry_path(workspace)),
        "approved_count": sum(1 for e in registry["entries"] if not e.get("revoked")),
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="私有蒸馏待审清单与显式人工晋级（严禁自动审批）")
    p.add_argument("--workspace", default=None, help="私有蒸馏根目录（默认本机 LOCALAPPDATA 下 TenderBlueprint/distill-six）")
    p.add_argument("--list-pending", action="store_true", help="只读列出待审卡")
    p.add_argument("--approve-ids", default=None, help="逗号分隔的待审 id（必须显式逐条列出）")
    p.add_argument("--revoke-ids", default=None, help="逗号分隔的已晋级 id（撤销台账）")
    p.add_argument("--reviewer", default=None, help="人工审校人（晋级/撤销必填）")
    p.add_argument("--note", default="", help="审批或撤销理由（晋级必填）")
    p.add_argument("--out", default=None, help="清单输出路径（--list-pending 时写入 JSON；省略则仅 stdout）")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    workspace = Path(args.workspace).expanduser() if args.workspace else default_workspace()
    if args.list_pending:
        report = list_pending(workspace)
        text = json.dumps(report, ensure_ascii=False, indent=2)
        if args.out:
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0
    if args.approve_ids is not None:
        ids = [s.strip() for s in (args.approve_ids or "").split(",") if s.strip()]
        try:
            result = approve_ids(workspace, ids, args.reviewer or "", args.note or "")
        except ValueError as exc:
            print(json.dumps({"ok": False, "code": "approve_rejected", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.revoke_ids is not None:
        ids = [s.strip() for s in (args.revoke_ids or "").split(",") if s.strip()]
        try:
            result = revoke_ids(workspace, ids, args.reviewer or "", args.note or "")
        except ValueError as exc:
            print(json.dumps({"ok": False, "code": "revoke_rejected", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    build_parser().print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
