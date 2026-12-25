"""读取正文模块及块索引。"""
import json
import re
from pathlib import Path

from .modules import ModuleDistillError, parse_body_markdown


def slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", str(value).lower()).strip("-") or "page"


class WorkspaceError(RuntimeError):

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def load_module_workspace(workspace_dir: Path | str) -> dict:
    """加载模块工作区（``modules/<id>/{meta,body}.json|md`` ＋目录序）。

    返回 ``{modules, texts_by_module, catalog, workspace_dir}``；块集合
    与 ``meta.blocks`` 不一致、目录损坏时显式报错，不静默补齐。
    """
    root = Path(workspace_dir).expanduser().resolve()
    modules_dir = root / "modules"
    if not modules_dir.is_dir():
        raise WorkspaceError("workspace_missing", f"模块工作区缺少 modules/ 目录: {root.name}", {})
    catalog = None
    catalog_order: list[str] = []
    catalog_path = root / "catalog.json"
    if catalog_path.is_file():
        try:
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise WorkspaceError("workspace_invalid", f"catalog.json 解析失败: {exc}", {}) from exc
        catalog_order = [str(m.get("module_id")) for m in catalog.get("modules") or []]
    by_id: dict[str, dict] = {}
    texts_by_module: dict[str, dict[str, str]] = {}
    for module_dir in sorted(p for p in modules_dir.iterdir() if p.is_dir()):
        meta_path = module_dir / "meta.json"
        body_path = module_dir / "body.md"
        if not meta_path.is_file() or not body_path.is_file():
            raise WorkspaceError(
                "workspace_invalid",
                f"模块目录缺少 meta.json/body.md: {module_dir.name}",
                {"module_id": module_dir.name},
            )
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise WorkspaceError("workspace_invalid", f"meta.json 解析失败: {exc}", {"module_id": module_dir.name}) from exc
        try:
            texts = parse_body_markdown(body_path.read_text(encoding="utf-8"))
        except ModuleDistillError as exc:
            raise WorkspaceError(exc.code, str(exc), exc.details) from exc
        meta_ids = [str(b.get("id")) for b in meta.get("blocks") or []]
        if set(texts) != set(meta_ids):
            raise WorkspaceError(
                "workspace_invalid",
                f"模块 {meta.get('module_id')} body.md 块集合与 meta.blocks 不一致",
                {"module_id": meta.get("module_id"), "body": sorted(texts), "meta": meta_ids},
            )
        by_id[str(meta.get("module_id"))] = meta
        texts_by_module[str(meta.get("module_id"))] = texts
    ordered = [by_id[mid] for mid in catalog_order if mid in by_id]
    ordered += [by_id[mid] for mid in sorted(by_id) if mid not in catalog_order]
    if not ordered:
        raise WorkspaceError("workspace_missing", "模块工作区无任何模块", {})
    return {
        "modules": ordered,
        "texts_by_module": texts_by_module,
        "catalog": catalog,
        "workspace_dir": root,
    }
