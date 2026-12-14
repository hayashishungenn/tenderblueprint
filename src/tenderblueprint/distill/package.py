"""自足内容包（S25a）：构建 / 校验 / 导入导出 / 撤销 / 回退 / 离线重建。

包契约（任务书第 3 节、ADR-0047）：

```text
<私有库>/
  releases/<版本>/
    manifest.json     包版本、兼容范围、模块/资产哈希、父版本、package_kind
    catalog.json      专业/工序/条件/参数键/版本/状态与可用模块清单
    modules/<模块ID>/{meta.json, body.md, visual.json}
    assets/           随包发布的去标识化资产（private 包允许）
    provenance.json   匿名来源编号、哈希、页段范围、取舍记录
    revocations.json  本发布版已应用的撤销快照（不参与模块哈希）
    reports/          build-report.json 与撤销报告等发布检查结果
  current.json        当前版本指针（原子替换，额外锁定字段原样保留）
  revocations.json    库级累计撤销清单（跨版本、回退后仍生效）
```

设计要点：

- ``build_release(workspace, out_dir, version, parent=None, package_kind)``
  的 ``out_dir`` 是私有库根目录；工作区只复制白名单内容
  （``modules/<ID>/{meta,body,visual}``、``assets/``、``provenance.json``），
  目录先在库内临时目录成套构建并自校验，通过后原子 rename 到
  ``releases/<版本>``，最后原子更新 ``current.json``；任一步失败都不触碰
  已发布版本与当前指针。
- ``package_kind`` 只有 ``private`` 与 ``public_synthetic``。公开合成包
  fail-closed：拒绝非匿名来源 ID（须为 ``dst-<hex>``）、绝对路径、私有
  批注标记与一切二进制资产（v1 公开包只发布文本模块）。
- 撤销是发布后隔离动作：``revoke_module`` 追加库级/发布版撤销清单并
  重写目录的可用清单（同时更新 manifest 中的 catalog 哈希），模块正文
  与资产哈希不变；已撤销模块退出可用目录与检索索引。回退
  （``rollback_release``）只移动当前指针并把库级撤销清单应用到目标
  版本目录，撤销材料不会因回退重新启用。
- ``rebuild_catalog`` 只读包内 ``meta/body/visual`` 重建目录与检索索引，
  不读原始资料根、不联网；原工作区隐藏/断开后仍可运行。
- 找不到私有包时 ``package_gap_report`` 只报告缺口，绝不用公开样例
  填充真实项目（返回的可用模块列表为空）。

本模块无 CLI（脚本入口见 ``scripts/distill_package.py``）；不修改
``distill.modules`` 的既有语义，只复用其序列化与校验函数。
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import stat
import tarfile
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

from ..workflow.state import is_link_or_junction
from .modules import (
    ModuleDistillError,
    _serialize_module,
    parse_body_markdown,
    reusable_blockers,
    validate_module,
)

READER_VERSION = "1.0.0"
FORMAT_NAME = "tenderblueprint-content-package"
FORMAT_VERSION = "1.0"
COMPAT_RANGE = ">=1.0.0,<2.0.0"
PACKAGE_KINDS = ("private", "public_synthetic")

MAX_ARCHIVE_MEMBERS = 1000
MAX_ARCHIVE_TOTAL_BYTES = 100 * 1024 * 1024
MAX_ARCHIVE_MEMBER_BYTES = 32 * 1024 * 1024
MAX_ASSET_BYTES = 64 * 1024 * 1024

_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9_.\-]+)?$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SYNTHETIC_SOURCE_RE = re.compile(r"^dst-[0-9a-f]{8,64}$")
_ABS_PATH_RE = re.compile(
    r"[A-Za-z]:[\\/]|\\\\[^\s\"']+|/(?:Users|home|private|var/folders)/|file://",
    re.IGNORECASE,
)
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(\s*([^)\s]+)")
_HTML_IMG_RE = re.compile(r"<img[^>]+src\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE)
_CSS_URL_RE = re.compile(r"url\(\s*['\"]?([^)'\"]+)['\"]?\s*\)", re.IGNORECASE)
_LATIN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.\-]{1,40}")
# 公开合成包禁止的私有批注标记（命中即拒绝；私有包不受此条约束）。
_PRIVATE_MARKERS = (
    "私有批注",
    "私有备注",
    "内部专用",
    "PRIVATE_NOTE",
    "private-note",
    "未脱敏",
)
_ASSET_EXECUTABLE_SUFFIXES = {
    ".exe", ".dll", ".so", ".dylib", ".bat", ".cmd", ".ps1", ".sh",
    ".com", ".msi", ".jar", ".py", ".pyc",
}
_ASSET_TEXT_SUFFIXES = {".txt", ".md", ".svg", ".json", ".csv", ".html", ".xml"}
_MODULE_FILES = ("meta.json", "body.md", "visual.json")
# current.json 中由发布/回退流程管理的字段；其余键视为旧项目锁定信息，
# 回退时原样保留（例如模板版本锁定、项目锁定列表）。
_CURRENT_MANAGED_KEYS = {
    "format_version", "version", "package_version", "release", "package_kind",
    "parent_version", "updated_at", "previous_version", "applied_revocations",
    "rolled_back_from",
}


class PackageError(RuntimeError):
    """内容包错误，``code`` 为稳定机器码（如 ``release_exists``）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 64), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _dumps(doc: object) -> bytes:
    return (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _is_link(path: Path) -> bool:
    """符号链接或 Windows junction 均视为链接（不跟随）。"""
    try:
        if path.is_symlink():
            return True
    except OSError:
        return True
    is_junction = getattr(path, "is_junction", None)
    if callable(is_junction):
        try:
            return bool(is_junction())
        except OSError:
            return True
    return False


def _lexists(path: Path) -> bool:
    return os.path.lexists(path)


def _safe_rel_posix(raw: object) -> str | None:
    """把外部给出的 POSIX 相对路径解析为安全成员名，不安全返回 None。

    拒绝绝对路径、盘符/UNC、反斜杠与 ``..`` 穿越（与安装脚本同一口径）。
    """
    if not isinstance(raw, str) or not raw or "\\" in raw:
        return None
    if PureWindowsPath(raw).drive or PureWindowsPath(raw).root:
        return None
    if PureWindowsPath(raw).is_absolute() or PurePosixPath(raw).is_absolute():
        return None
    parts = PurePosixPath(raw).parts
    if not parts or any(part in ("..", "") for part in parts):
        return None
    return "/".join(parts)


def _walk_errors(root: Path) -> list[dict]:
    """巡查目录树中的符号链接/junction，逐项报错（不跟随链接下降）。"""
    errors: list[dict] = []
    if _is_link(root):
        return [{"code": "symlink_forbidden", "path": str(root), "detail": "根目录本身是符号链接"}]
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        for name in list(dirnames):
            entry = Path(dirpath) / name
            if _is_link(entry):
                errors.append(
                    {"code": "symlink_forbidden", "path": str(entry), "detail": "目录是符号链接/junction"}
                )
                dirnames.remove(name)
        for name in filenames:
            entry = Path(dirpath) / name
            if _is_link(entry):
                errors.append(
                    {"code": "symlink_forbidden", "path": str(entry), "detail": "文件是符号链接"}
                )
            elif not entry.is_file():
                errors.append(
                    {"code": "not_regular_file", "path": str(entry), "detail": "不是普通文件"}
                )
    return errors


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """同目录临时文件 + os.replace 原子落盘。"""
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".tenderblueprint-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, doc: object) -> None:
    _atomic_write_bytes(path, _dumps(doc))


def _load_json(path: Path) -> tuple[object | None, list[dict]]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, [{"code": "file_unreadable", "path": str(path), "detail": str(exc)}]
    try:
        return json.loads(text), []
    except json.JSONDecodeError as exc:
        return None, [{"code": "json_invalid", "path": str(path), "detail": str(exc)}]


def _abs_hits(text: str) -> list[str]:
    return sorted({m.group(0)[:40] for m in _ABS_PATH_RE.finditer(text or "")})


def _external_refs(text: str) -> list[str]:
    """提取正文/视觉中的图片与资源引用目标（Markdown 图、img、url()）。"""
    targets: list[str] = []
    for pattern in (_MD_IMAGE_RE, _HTML_IMG_RE, _CSS_URL_RE):
        targets.extend(pattern.findall(text or ""))
    return targets


def _ref_is_external(target: str, allowed_assets: set[str]) -> bool:
    """引用是否构成外部依赖：外链/绝对路径/穿越/未随包登记的相对路径。"""
    lowered = target.lower()
    if lowered.startswith(("http://", "https://", "file:", "//")):
        return True
    if lowered.startswith("data:"):
        return False  # 内嵌数据，自足
    if "\\" in target or PureWindowsPath(target).drive or PureWindowsPath(target).is_absolute():
        return True
    if PurePosixPath(target).is_absolute():
        return True
    if any(part == ".." for part in PurePosixPath(target).parts):
        return True
    if target.startswith("assets/"):
        return target not in allowed_assets
    return True  # 其余相对引用不在 assets/ 白名单内，一律视为外部依赖


def _collect_source_ids(obj: object) -> list[str]:
    found: list[str] = []

    def _walk(value: object) -> None:
        if isinstance(value, dict):
            sid = value.get("source_id")
            if isinstance(sid, str) and sid:
                found.append(sid)
            for item in value.values():
                _walk(item)
        elif isinstance(value, list):
            for item in value:
                _walk(item)

    _walk(obj)
    return found


def _err(code: str, path: str, detail: str) -> dict:
    return {"code": code, "path": path, "detail": detail}


def _resolve_release(path: Path | str) -> tuple[Path | None, Path | None, dict | None, list[dict]]:
    """返回 (library_root, release_dir, current_doc, errors)。"""
    p = Path(path).expanduser()
    errors: list[dict] = []
    if p.name == "current.json" and p.parent.is_dir():
        library = p.parent.resolve()
        doc, errs = _load_json(p)
        errors.extend(errs)
        if isinstance(doc, dict):
            version = str(doc.get("package_version") or doc.get("version") or "")
            # R2.2.10：同上，非法版本不得拼接到 releases/ 路径。
            if version and not _VERSION_RE.fullmatch(version):
                errors.append(_err("version_invalid", "current.json", f"current 版本不合法: {version!r}"))
                return library, None, doc, errors
            release = library / "releases" / version if version else None
            return library, release, doc, errors
        return library, None, None, errors
    if not p.exists():
        errors.append(_err("path_missing", str(p), "路径不存在"))
        return None, None, None, errors
    resolved = p.resolve()
    if (resolved / "manifest.json").is_file():
        library = resolved.parent.parent if resolved.parent.name == "releases" else None
        return library, resolved, None, errors
    if (resolved / "current.json").is_file():
        doc, errs = _load_json(resolved / "current.json")
        errors.extend(errs)
        version = ""
        if isinstance(doc, dict):
            version = str(doc.get("package_version") or doc.get("version") or "")
            # R2.2.10：current.json 的 version 须 fullmatch 合法单段版本，
            # 否则 releases/<恶意版本> 可穿越目录拼接到任意路径。
            if version and not _VERSION_RE.fullmatch(version):
                errors.append(_err("version_invalid", "current.json", f"current 版本不合法: {version!r}"))
                return resolved, None, doc, errors
        release = resolved / "releases" / version if version else None
        return resolved, release, doc if isinstance(doc, dict) else None, errors
    errors.append(
        _err("release_invalid", str(p), "既不是发布目录（缺 manifest.json）也不是库根（缺 current.json）")
    )
    return None, None, None, errors


def _resolve_library(path: Path | str) -> tuple[Path | None, dict | None, list[dict]]:
    """返回 (library_root, current_doc, errors)。"""
    p = Path(path).expanduser()
    errors: list[dict] = []
    if p.name == "current.json":
        if not p.parent.is_dir():
            return None, None, [_err("path_missing", str(p), "current.json 所在目录不存在")]
        doc, errs = _load_json(p)
        return p.parent.resolve(), doc if isinstance(doc, dict) else None, errs
    if not p.exists():
        return None, None, [_err("path_missing", str(p), "路径不存在")]
    resolved = p.resolve()
    if (resolved / "manifest.json").is_file() and resolved.parent.name == "releases":
        return resolved.parent.parent, None, errors
    if (resolved / "current.json").is_file() or (resolved / "releases").is_dir():
        doc = None
        if (resolved / "current.json").is_file():
            loaded, errs = _load_json(resolved / "current.json")
            errors.extend(errs)
            doc = loaded if isinstance(loaded, dict) else None
        return resolved, doc, errors
    return None, None, [_err("library_invalid", str(p), "既不是私有库根也不是 releases/ 下的发布目录")]


def _read_revocation_records(library: Path | None, release: Path | None) -> list[dict]:
    """合并库级与发布版撤销清单（按 module_id 去重，保留最早记录）。"""
    merged: dict[str, dict] = {}
    for base in (library, release):
        if base is None:
            continue
        path = base / "revocations.json"
        # 首次撤销前库根允许没有累计清单，但每个发布版都必须携带快照。
        if base == library and not _lexists(path):
            continue
        if _is_link(path) or not path.is_file():
            raise PackageError("revocation_invalid", "撤销清单缺失或非普通文件")
        doc, errs = _load_json(path)
        if (errs or not isinstance(doc, dict) or doc.get("format_version") != FORMAT_VERSION
                or not isinstance(doc.get("revocations"), list)):
            raise PackageError("revocation_invalid", "撤销清单损坏或格式不符", {"errors": errs})
        for record in doc["revocations"]:
            fields = ("module_id", "reason", "revoked_at", "release_version")
            if (not isinstance(record, dict)
                    or any(not isinstance(record.get(k), str) or not record[k].strip() for k in fields)
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", record["module_id"])
                    or not _VERSION_RE.fullmatch(record["release_version"])):
                raise PackageError("revocation_invalid", "撤销记录缺少有效的模块、原因、时间或版本")
            mid = record["module_id"]
            if mid not in merged:
                merged[mid] = copy.deepcopy(record)
    return [merged[mid] for mid in sorted(merged)]


def _revoked_ids(library: Path | None, release: Path | None) -> set[str]:
    return {str(r["module_id"]) for r in _read_revocation_records(library, release)}


def _write_revocation_records(library: Path | None, release: Path | None, records: list[dict]) -> None:
    doc = {"format_version": FORMAT_VERSION, "revocations": records}
    for base in (library, release):
        if base is not None and base.is_dir():
            _atomic_write_json(base / "revocations.json", doc)


def _catalog_entry(meta: dict) -> dict:
    entry = {
        "module_id": meta.get("module_id"),
        "version": meta.get("version"),
        "status": meta.get("status"),
        "topics": list(meta.get("topics") or []),
        "requires": list(meta.get("requires") or []),
        "excludes": list(meta.get("excludes") or []),
        "parameter_keys": [p.get("key") for p in meta.get("parameters") or [] if isinstance(p, dict)],
        "block_count": len(meta.get("blocks") or []),
    }
    for optional in ("branch_of", "mutually_exclusive_with"):
        if meta.get(optional):
            entry[optional] = copy.deepcopy(meta[optional])
    return entry


def _available_ids(entries: list[dict], revoked: set[str]) -> list[str]:
    return sorted(
        str(e["module_id"])
        for e in entries
        if e.get("status") == "reusable" and str(e.get("module_id")) not in revoked
    )


def _affected_modules(entries: list[dict], module_id: str) -> list[dict]:
    """依赖反查：branch_of（分支依赖主干）与 mutually_exclusive_with（互斥声明）。"""
    reverse: dict[str, list[tuple[str, str]]] = {}
    for entry in entries:
        dependent = str(entry.get("module_id") or "")
        parent = entry.get("branch_of")
        if isinstance(parent, str) and parent:
            reverse.setdefault(parent, []).append((dependent, "branch_of"))
        for other in entry.get("mutually_exclusive_with") or []:
            if isinstance(other, str) and other:
                reverse.setdefault(other, []).append((dependent, "mutually_exclusive_with"))
    found: dict[str, str] = {}
    queue = [module_id]
    seen = {module_id}
    while queue:
        current = queue.pop(0)
        for dependent, relation in reverse.get(current, []):
            if dependent in seen:
                continue
            seen.add(dependent)
            found[dependent] = relation
            queue.append(dependent)
    return [
        {"module_id": mid, "relation": found[mid], "via_module_id": module_id}
        for mid in sorted(found)
    ]


def _normalize_projects(projects) -> list[dict]:
    normalized: list[dict] = []
    for item in projects or []:
        if isinstance(item, dict):
            normalized.append(item)
        elif isinstance(item, (str, Path)):
            doc, errs = _load_json(Path(item))
            if errs:
                continue
            if isinstance(doc, dict):
                normalized.append(doc)
            elif isinstance(doc, list):
                normalized.extend(x for x in doc if isinstance(x, dict))
    return normalized


def _affected_projects(projects, module_id: str, release_version: str | None) -> list[dict]:
    """项目锁定清单反查：引用了被撤销模块、或仅锁定了该包版本的项目。"""
    affected: list[dict] = []
    for project in _normalize_projects(projects):
        refs: set[str] = set()
        for key in ("modules", "module_ids", "used_modules", "module_refs"):
            raw = project.get(key)
            if isinstance(raw, list):
                for ref in raw:
                    if isinstance(ref, str):
                        refs.add(ref)
                    elif isinstance(ref, dict) and ref.get("module_id"):
                        refs.add(str(ref["module_id"]))
        locked = str(
            project.get("locked_package_version")
            or project.get("package_version")
            or project.get("version")
            or ""
        )
        project_id = str(project.get("project_id") or project.get("id") or "")
        if module_id in refs:
            affected.append(
                {"project_id": project_id, "locked_package_version": locked,
                 "relation": "references_revoked_module"}
            )
        elif not refs and locked and release_version and locked == release_version:
            affected.append(
                {"project_id": project_id, "locked_package_version": locked,
                 "relation": "locked_version_unscoped"}
            )
    return affected


def _apply_revocations(release_dir: Path, revoked: set[str]) -> bool:
    """隔离已撤销模块：重算 catalog 可用清单并同步 manifest 的 catalog 哈希。

    只改 ``catalog.json`` 的 ``available_module_ids``/``revoked_module_ids``
    与 ``manifest.json`` 的 ``revoked_modules``/``catalog_sha256``，
    模块正文与资产哈希保持不变。返回是否发生了改写。
    """
    manifest_path = release_dir / "manifest.json"
    catalog_path = release_dir / "catalog.json"
    manifest, m_errs = _load_json(manifest_path)
    catalog, c_errs = _load_json(catalog_path)
    if m_errs or c_errs or not isinstance(manifest, dict) or not isinstance(catalog, dict):
        return False
    entries = [e for e in catalog.get("modules") or [] if isinstance(e, dict)]
    new_available = _available_ids(entries, revoked)
    new_revoked = sorted(revoked)
    if (
        catalog.get("available_module_ids") == new_available
        and catalog.get("revoked_module_ids") == new_revoked
        and manifest.get("revoked_modules") == new_revoked
    ):
        return False
    catalog = dict(catalog)
    catalog["available_module_ids"] = new_available
    catalog["revoked_module_ids"] = new_revoked
    catalog_bytes = _dumps(catalog)
    _atomic_write_bytes(catalog_path, catalog_bytes)
    manifest = dict(manifest)
    manifest["revoked_modules"] = new_revoked
    manifest["catalog_sha256"] = _sha256_bytes(catalog_bytes)
    _atomic_write_json(manifest_path, manifest)
    return True


def _search_terms(meta: dict, block_texts: dict[str, str]) -> list[str]:
    terms: set[str] = set()
    for topic in meta.get("topics") or []:
        terms.add(str(topic))
    for param in meta.get("parameters") or []:
        if isinstance(param, dict):
            if param.get("key"):
                terms.add(str(param["key"]))
            if param.get("label"):
                terms.add(str(param["label"]))
    for text in block_texts.values():
        for token in _LATIN_TOKEN_RE.findall(text):
            terms.add(token.lower())
    return sorted(terms)


def _whitelist_provenance(raw: object) -> dict:
    """provenance 只保留白名单键集（匿名来源/哈希/定位/取舍记录）。"""
    if not isinstance(raw, dict):
        return {}
    kept: dict = {}
    for key in ("synthetic", "note", "catalog_version"):
        if key in raw:
            kept[key] = copy.deepcopy(raw[key])
    sources = []
    for item in raw.get("sources") or []:
        if isinstance(item, dict):
            source = {
                k: copy.deepcopy(item[k])
                for k in ("source_key", "source_id", "sha256", "format", "paragraphs")
                if k in item
            }
            if source.get("source_id"):
                sources.append(source)
    if sources:
        kept["sources"] = sources
    decisions = []
    for item in raw.get("decisions") or []:
        if isinstance(item, dict):
            decisions.append(
                {
                    k: copy.deepcopy(item[k])
                    for k in ("block_id", "module_id", "decision", "reason", "source_ids")
                    if k in item
                }
            )
    if decisions:
        kept["decisions"] = decisions
    return kept


def _public_text_errors(rel: str, text: str) -> list[dict]:
    errors = []
    for marker in _PRIVATE_MARKERS:
        if marker in text:
            errors.append(
                _err("public_private_marker", rel, f"公开合成包含私有批注标记: {marker}")
            )
    return errors


def build_release(
    workspace: Path | str,
    out_dir: Path | str,
    version: str,
    parent: str | None = None,
    package_kind: str = "private",
    *,
    created_at: str | None = None,
) -> dict:
    """从模块工作区构建一个自足发布版并原子发布到 ``<out_dir>/releases/<version>``。

    ``workspace`` 为 ``write_module_workspace`` 的写出目录（或同构目录，
    含 ``modules/<ID>/{meta,body,visual}``，可带 ``catalog.json``、
    ``provenance.json``、``assets/``）。只复制白名单字段；计算模块与资产
    SHA-256；自足校验（无绝对路径、无符号链接/junction、无外部图片依赖、
    body/meta/visual 一致、资产存在）；公开合成包额外拒绝私有来源 ID、
    私有路径/批注与全部二进制资产。先在库内临时目录成套构建并校验，
    通过后原子 rename 发布并原子更新 ``current.json``，失败保留旧版本。
    """
    if package_kind not in PACKAGE_KINDS:
        raise PackageError(
            "package_kind_invalid", f"未知 package_kind: {package_kind!r}（允许: {list(PACKAGE_KINDS)}）",
            {"package_kind": package_kind},
        )
    if not _VERSION_RE.match(version or ""):
        raise PackageError(
            "version_invalid", f"发布版本须为 X.Y.Z[[-+后缀]] 形式: {version!r}", {"version": version}
        )
    workspace = Path(workspace).expanduser().resolve()
    # R1.11：链接检查须在未 resolve 的词法路径上进行——先 resolve
    # 再查 _is_link 恒为 False（链接组件已被解析掉）。
    library_lexical = Path(out_dir).expanduser()
    if not library_lexical.is_absolute():
        library_lexical = Path.cwd() / library_lexical
    if is_link_or_junction(library_lexical):
        raise PackageError("symlink_forbidden", f"库输出路径本身是符号链接: {library_lexical}")
    library = library_lexical.resolve()
    if not workspace.is_dir() or not (workspace / "modules").is_dir():
        raise PackageError(
            "workspace_invalid", f"工作区不合法（缺 modules/ 目录）: {workspace}",
            {"workspace": str(workspace)},
        )
    target = library / "releases" / version
    if _lexists(target):
        raise PackageError(
            "release_exists", f"发布版本已存在，拒绝覆盖: {version}（保留旧版本）", {"version": version}
        )

    errors: list[dict] = []
    contents: dict[str, bytes] = {}
    metas: dict[str, dict] = {}
    asset_bytes: dict[str, bytes] = {}

    # ---- 资产（白名单树内巡查链接与体积） ---------------------------------
    assets_root = workspace / "assets"
    if assets_root.exists():
        if _is_link(assets_root) or not assets_root.is_dir():
            errors.append(_err("symlink_forbidden", str(assets_root), "assets/ 是符号链接或不是目录"))
        else:
            errors.extend(_walk_errors(assets_root))
            for dirpath, _dirnames, filenames in os.walk(assets_root):
                for name in sorted(filenames):
                    src = Path(dirpath) / name
                    rel = "assets/" + src.relative_to(assets_root).as_posix()
                    # R1.11：资产文件为链接时立即 continue，不得 stat/read
                    # 跟随链接（断链时 stat 抛未包装 OSError 中断整批）。
                    if is_link_or_junction(src):
                        errors.append(_err("symlink_forbidden", rel, "资产是符号链接/junction"))
                        continue
                    if src.suffix.lower() in _ASSET_EXECUTABLE_SUFFIXES:
                        errors.append(_err("asset_forbidden", rel, "可执行类资产禁止随包发布"))
                        continue
                    try:
                        size = src.stat().st_size
                    except OSError as exc:
                        errors.append(_err("asset_unreadable", rel, f"资产无法读取: {exc}"))
                        continue
                    if size > MAX_ASSET_BYTES:
                        errors.append(_err("asset_too_large", rel, "资产超过单文件体积上限"))
                        continue
                    try:
                        asset_bytes[rel] = src.read_bytes()
                    except OSError as exc:
                        errors.append(_err("asset_unreadable", rel, f"资产无法读取: {exc}"))
    if package_kind == "public_synthetic" and asset_bytes:
        errors.append(
            _err("public_asset_forbidden", "assets/", "公开合成包 v1 只发布文本模块，拒绝一切二进制资产")
        )
    allowed_assets = set(asset_bytes)

    # ---- 模块（白名单复制 + 一致性校验） -----------------------------------
    modules_root = workspace / "modules"
    if _is_link(modules_root):
        errors.append(_err("symlink_forbidden", str(modules_root), "modules/ 是符号链接"))
        module_dirs: list[Path] = []
    else:
        module_dirs = sorted((d for d in modules_root.iterdir() if d.is_dir()), key=lambda d: d.name)
    if not module_dirs and not errors:
        errors.append(_err("workspace_empty", str(modules_root), "工作区没有任何模块目录"))
    for module_dir in module_dirs:
        mid = module_dir.name
        if _is_link(module_dir):
            errors.append(_err("symlink_forbidden", str(module_dir), "模块目录是符号链接/junction"))
            continue
        present = sorted(p.name for p in module_dir.iterdir())
        module_bad = False
        for required in _MODULE_FILES:
            if required not in present:
                errors.append(_err("module_file_missing", f"modules/{mid}/{required}", "模块文件缺失"))
                module_bad = True
        for extra in sorted(set(present) - set(_MODULE_FILES)):
            errors.append(
                _err("workspace_extra_file", f"modules/{mid}/{extra}", "模块目录只允许 meta/body/visual 白名单文件")
            )
            module_bad = True
        if module_bad:
            continue
        files: dict[str, bytes] = {}
        texts: dict[str, str] = {}
        readable = True
        for name in _MODULE_FILES:
            # R1.11：逐文件查链接再读，防模块内文件符号链接逃逸。
            member_path = module_dir / name
            if is_link_or_junction(member_path):
                errors.append(_err("symlink_forbidden", f"modules/{mid}/{name}", "模块文件是符号链接/junction"))
                readable = False
                continue
            try:
                files[name] = member_path.read_bytes()
            except OSError as exc:
                errors.append(_err("module_file_unreadable", f"modules/{mid}/{name}", f"模块文件无法读取: {exc}"))
                readable = False
                continue
            try:
                texts[name] = files[name].decode("utf-8")
            except UnicodeDecodeError:
                errors.append(_err("file_not_utf8", f"modules/{mid}/{name}", "模块文件不是 UTF-8 文本"))
                readable = False
        if not readable:
            continue
        try:
            meta = json.loads(texts["meta.json"])
        except json.JSONDecodeError as exc:
            errors.append(_err("json_invalid", f"modules/{mid}/meta.json", str(exc)))
            continue
        if not isinstance(meta, dict):
            errors.append(_err("json_invalid", f"modules/{mid}/meta.json", "meta 顶层须为对象"))
            continue
        if str(meta.get("module_id") or "") != mid:
            errors.append(
                _err("module_id_mismatch", f"modules/{mid}/meta.json",
                     f"目录名 {mid} 与 meta.module_id={meta.get('module_id')!r} 不一致")
            )
        try:
            block_texts = parse_body_markdown(texts["body.md"])
        except ModuleDistillError as exc:
            errors.append(_err("body_invalid", f"modules/{mid}/body.md", str(exc)))
            continue
        module_errors = list(validate_module(meta, block_texts))
        for blocker in reusable_blockers(meta, block_texts):
            if blocker not in module_errors:
                module_errors.append(blocker)
        for detail in module_errors:
            errors.append(_err("module_invalid", f"modules/{mid}/meta.json", detail))
        try:
            visual = json.loads(texts["visual.json"])
        except json.JSONDecodeError as exc:
            errors.append(_err("json_invalid", f"modules/{mid}/visual.json", str(exc)))
            continue
        if not isinstance(visual, dict) or set(visual) - {"module_id", "layout", "blocks"}:
            errors.append(
                _err("visual_invalid", f"modules/{mid}/visual.json", "visual.json 只允许 module_id/layout/blocks")
            )
            continue
        if visual.get("module_id") != mid:
            errors.append(
                _err("visual_invalid", f"modules/{mid}/visual.json", "visual.module_id 与目录/模块不一致")
            )
        meta_visual = meta.get("visual") or {}
        if visual.get("layout") != meta_visual.get("layout") or list(visual.get("blocks") or []) != list(
            meta_visual.get("blocks") or []
        ):
            errors.append(
                _err("visual_mismatch", f"modules/{mid}/visual.json", "visual.json 与 meta.visual 不一致")
            )
        serialized = _serialize_module(meta)
        contents[f"modules/{mid}/meta.json"] = _dumps(serialized)
        contents[f"modules/{mid}/body.md"] = files["body.md"]
        contents[f"modules/{mid}/visual.json"] = _dumps(
            {"module_id": mid, "layout": visual.get("layout"), "blocks": list(visual.get("blocks") or [])}
        )
        metas[mid] = serialized
        # 自足扫描：绝对路径、外部引用、公开包私有内容
        for rel, text in ((f"modules/{mid}/body.md", texts["body.md"]),
                          (f"modules/{mid}/meta.json", texts["meta.json"]),
                          (f"modules/{mid}/visual.json", texts["visual.json"])):
            for hit in _abs_hits(text):
                errors.append(_err("abs_path_forbidden", rel, f"含绝对路径形文本: {hit}"))
            for target_ref in _external_refs(text):
                if _ref_is_external(target_ref, allowed_assets):
                    errors.append(
                        _err("external_reference", rel, f"外部图片/资源引用不随包发布: {target_ref[:80]}")
                    )
            if package_kind == "public_synthetic":
                errors.extend(_public_text_errors(rel, text))
        if package_kind == "public_synthetic":
            for sid in sorted(set(_collect_source_ids(meta))):
                if not _SYNTHETIC_SOURCE_RE.match(sid):
                    errors.append(
                        _err("public_private_source_id", f"modules/{mid}/meta.json",
                             f"公开合成包只允许匿名 dst- 来源 ID: {sid}")
                    )
            note = str((meta.get("review") or {}).get("note") or "")
            if "私有" in note:
                errors.append(
                    _err("public_private_marker", f"modules/{mid}/meta.json", "公开合成包复核批注含私有标记: 私有")
                )

    if errors:
        raise PackageError(
            "build_validation_failed",
            f"工作区校验失败，拒绝构建发布版 {version}（旧版本与当前指针未触碰）",
            {"errors": errors},
        )

    # ---- catalog 与 provenance（重算目录，不信任工作区自报集合） -----------
    if (workspace / "catalog.json").is_file():
        workspace_catalog, cat_errs = _load_json(workspace / "catalog.json")
        if cat_errs:
            raise PackageError("catalog_invalid", "工作区 catalog.json 解析失败", {"errors": cat_errs})
        declared = {
            str(e.get("module_id"))
            for e in (workspace_catalog.get("modules") or [])
            if isinstance(e, dict) and e.get("module_id")
        } if isinstance(workspace_catalog, dict) else set()
        if declared != set(metas):
            raise PackageError(
                "catalog_mismatch",
                "工作区 catalog 模块集合与 modules/ 不一致，拒绝按自报目录发包",
                {"catalog": sorted(declared), "actual": sorted(metas)},
            )

    provenance: dict = {}
    if (workspace / "provenance.json").is_file():
        raw_provenance, prov_errs = _load_json(workspace / "provenance.json")
        if prov_errs:
            raise PackageError("provenance_invalid", "工作区 provenance.json 解析失败", {"errors": prov_errs})
        provenance = _whitelist_provenance(raw_provenance)
    if not provenance:
        derived_ids = sorted({sid for meta in metas.values() for sid in _collect_source_ids(meta)})
        provenance = {
            "synthetic": package_kind == "public_synthetic",
            "sources": [{"source_id": sid} for sid in derived_ids],
        }
    provenance_text = json.dumps(provenance, ensure_ascii=False)
    prov_abs = _abs_hits(provenance_text)
    if prov_abs:
        raise PackageError(
            "build_validation_failed", "provenance 含绝对路径形文本，拒绝发包", {"errors": prov_abs}
        )
    if package_kind == "public_synthetic":
        pub_errors = _public_text_errors("provenance.json", provenance_text)
        if provenance.get("synthetic") is not True:
            pub_errors.append(
                _err("public_provenance_not_synthetic", "provenance.json",
                     "公开合成包的 provenance 必须声明 synthetic=true")
            )
        for sid in sorted(set(_collect_source_ids(provenance))):
            if not _SYNTHETIC_SOURCE_RE.match(sid):
                pub_errors.append(
                    _err("public_private_source_id", "provenance.json",
                         f"公开合成包只允许匿名 dst- 来源 ID: {sid}")
                )
        if pub_errors:
            raise PackageError(
                "build_validation_failed", "工作区校验失败，拒绝构建公开合成包", {"errors": pub_errors}
            )

    existing_revocations = _read_revocation_records(library if library.is_dir() else None, None)
    revoked_at_build = sorted({str(r["module_id"]) for r in existing_revocations} & set(metas))
    entries = [_catalog_entry(metas[mid]) for mid in sorted(metas)]
    catalog_doc = {
        "catalog_version": "1.0.0",
        "package_version": version,
        "package_kind": package_kind,
        "modules": entries,
        "available_module_ids": _available_ids(entries, set(revoked_at_build)),
        "revoked_module_ids": revoked_at_build,
    }
    contents["provenance.json"] = _dumps(provenance)
    contents["catalog.json"] = _dumps(catalog_doc)
    contents["revocations.json"] = _dumps(
        {"format_version": FORMAT_VERSION, "revocations": existing_revocations}
    )
    for rel, data in sorted(asset_bytes.items()):
        contents[rel] = data
        if Path(rel).suffix.lower() in _ASSET_TEXT_SUFFIXES:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            for hit in _abs_hits(text):
                raise PackageError(
                    "build_validation_failed", f"资产 {rel} 含绝对路径形文本: {hit}", {"errors": [hit]}
                )

    created = created_at or _now_iso()
    if parent is None and (library / "current.json").is_file():
        current_doc, _errs = _load_json(library / "current.json")
        if isinstance(current_doc, dict):
            parent = str(current_doc.get("package_version") or current_doc.get("version") or "") or None

    manifest_modules: dict[str, dict] = {}
    for mid in sorted(metas):
        manifest_modules[mid] = {
            "version": metas[mid].get("version"),
            "status": metas[mid].get("status"),
            "meta_sha256": _sha256_bytes(contents[f"modules/{mid}/meta.json"]),
            "body_sha256": _sha256_bytes(contents[f"modules/{mid}/body.md"]),
            "visual_sha256": _sha256_bytes(contents[f"modules/{mid}/visual.json"]),
        }
    manifest_assets = {
        rel: {"sha256": _sha256_bytes(data), "size": len(data)}
        for rel, data in sorted(asset_bytes.items())
    }
    manifest = {
        "format": FORMAT_NAME,
        "format_version": FORMAT_VERSION,
        "package_version": version,
        "version": version,
        "package_kind": package_kind,
        "parent_version": parent,
        "created_at": created,
        "compat_range": COMPAT_RANGE,
        "min_reader_version": READER_VERSION,
        "catalog_sha256": _sha256_bytes(contents["catalog.json"]),
        "provenance_sha256": _sha256_bytes(contents["provenance.json"]),
        "modules": manifest_modules,
        "assets": manifest_assets,
        "revoked_modules": revoked_at_build,
    }
    contents["manifest.json"] = _dumps(manifest)

    build_report = {
        "ok": True,
        "package_version": version,
        "package_kind": package_kind,
        "parent_version": parent,
        "created_at": created,
        "module_count": len(metas),
        "modules": [
            {"module_id": mid, "status": metas[mid].get("status")} for mid in sorted(metas)
        ],
        "asset_count": len(asset_bytes),
        "revoked_applied": revoked_at_build,
        "checks": [
            "self_contained_no_absolute_paths",
            "no_symlinks_or_junctions",
            "no_external_references",
            "body_meta_visual_consistency",
            "module_and_asset_sha256",
        ] + (["public_synthetic_private_scan"] if package_kind == "public_synthetic" else []),
    }
    contents["reports/build-report.json"] = _dumps(build_report)

    # ---- 临时目录成套构建 + 自校验 + 原子发布 ------------------------------
    library.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix=f".build-{version}-", dir=str(library)))
    try:
        for rel, data in sorted(contents.items()):
            dest = tmp_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        (tmp_dir / "assets").mkdir(parents=True, exist_ok=True)
        (tmp_dir / "reports").mkdir(parents=True, exist_ok=True)
        report = _validate_release_dir(tmp_dir, library)
        if not report["ok"]:
            raise PackageError(
                "build_validation_failed",
                "发布版自校验未通过，拒绝发布（旧版本与当前指针未触碰）",
                {"errors": report["errors"]},
            )
    except BaseException:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise

    releases_root = library / "releases"
    releases_root.mkdir(parents=True, exist_ok=True)
    if _lexists(target):
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise PackageError(
            "release_exists", f"发布版本已存在，拒绝覆盖: {version}（保留旧版本）", {"version": version}
        )
    try:
        tmp_dir.rename(target)
    except BaseException:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise

    # 原子更新当前指针；旧指针的非管理字段（旧项目锁定）原样保留。
    extras: dict = {}
    previous_version: str | None = None
    if (library / "current.json").is_file():
        old_current, _errs = _load_json(library / "current.json")
        if isinstance(old_current, dict):
            previous_version = str(
                old_current.get("package_version") or old_current.get("version") or ""
            ) or None
            extras = {
                k: copy.deepcopy(v) for k, v in old_current.items() if k not in _CURRENT_MANAGED_KEYS
            }
    current_doc = {
        "format_version": FORMAT_VERSION,
        "version": version,
        "package_version": version,
        "release": f"releases/{version}",
        "package_kind": package_kind,
        "parent_version": parent,
        "previous_version": previous_version,
        "updated_at": created,
        "applied_revocations": revoked_at_build,
    }
    current_doc.update(extras)
    _atomic_write_json(library / "current.json", current_doc)

    return {
        "ok": True,
        "package_version": version,
        "package_kind": package_kind,
        "parent_version": parent,
        "created_at": created,
        "release_dir": str(target),
        "current_version": version,
        "module_count": len(metas),
        "asset_count": len(asset_bytes),
        "revoked_applied": revoked_at_build,
    }


def _load_module_schema():
    try:
        from jsonschema import Draft202012Validator

        from tenderblueprint.resources import resource_root

        schema_path = resource_root("schemas") / "distill-module.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        return Draft202012Validator(schema)
    except Exception:
        return None


def _validate_release_dir(release_dir: Path, library: Path | None = None) -> dict:
    errors: list[dict] = []
    warnings: list[dict] = []

    def report(package_version=None, package_kind=None) -> dict:
        return {
            "ok": not errors,
            "package_version": package_version,
            "package_kind": package_kind,
            "release_dir": str(release_dir),
            "errors": errors,
            "warnings": warnings,
            "modules": {},
            "assets": {},
            "available_module_ids": [],
            "revoked_module_ids": [],
        }

    if not release_dir.is_dir():
        errors.append(_err("release_missing", str(release_dir), "发布目录不存在"))
        return report()
    errors.extend(_walk_errors(release_dir))

    manifest_path = release_dir / "manifest.json"
    if not manifest_path.is_file():
        errors.append(_err("manifest_missing", str(manifest_path), "manifest.json 缺失"))
        return report()
    manifest, errs = _load_json(manifest_path)
    errors.extend(errs)
    if not isinstance(manifest, dict):
        errors.append(_err("manifest_invalid", str(manifest_path), "manifest 顶层须为对象"))
        return report()
    package_version = manifest.get("package_version") or manifest.get("version")
    package_kind = manifest.get("package_kind")
    if manifest.get("format") != FORMAT_NAME:
        errors.append(_err("manifest_invalid", "manifest.json", f"format 不匹配: {manifest.get('format')!r}"))
    format_version = str(manifest.get("format_version") or "")
    if not format_version.startswith("1."):
        errors.append(
            _err("incompatible_format", "manifest.json", f"不支持的 format_version: {format_version!r}")
        )
    if package_kind not in PACKAGE_KINDS:
        errors.append(_err("manifest_invalid", "manifest.json", f"package_kind 不合法: {package_kind!r}"))
    if not isinstance(package_version, str) or not _VERSION_RE.match(package_version):
        errors.append(_err("manifest_invalid", "manifest.json", f"package_version 不合法: {package_version!r}"))
    if release_dir.parent.name == "releases" and isinstance(package_version, str) and package_version:
        if release_dir.name != package_version:
            errors.append(
                _err("version_mismatch", str(release_dir),
                     f"目录名 {release_dir.name} 与 manifest 版本 {package_version} 不一致")
            )
    for field in ("created_at", "compat_range"):
        if not manifest.get(field):
            errors.append(_err("manifest_invalid", "manifest.json", f"缺少字段: {field}"))

    # ---- catalog / provenance ---------------------------------------------
    catalog: dict = {}
    catalog_path = release_dir / "catalog.json"
    if not catalog_path.is_file():
        errors.append(_err("catalog_missing", str(catalog_path), "catalog.json 缺失"))
    else:
        loaded, cat_errs = _load_json(catalog_path)
        errors.extend(cat_errs)
        if isinstance(loaded, dict):
            catalog = loaded
            if manifest.get("catalog_sha256") and _sha256_file(catalog_path) != manifest["catalog_sha256"]:
                errors.append(_err("hash_mismatch", "catalog.json", "catalog 哈希与 manifest 不一致"))
        else:
            errors.append(_err("catalog_invalid", str(catalog_path), "catalog 顶层须为对象"))

    provenance_path = release_dir / "provenance.json"
    if not provenance_path.is_file():
        errors.append(_err("provenance_missing", str(provenance_path), "provenance.json 缺失"))
    elif manifest.get("provenance_sha256") and _sha256_file(provenance_path) != manifest["provenance_sha256"]:
        errors.append(_err("hash_mismatch", "provenance.json", "provenance 哈希与 manifest 不一致"))
    # R2.2.10：provenance.json 同样执行绝对路径扫描（此前仅公开包扫描）。
    if provenance_path.is_file():
        try:
            _prov_text = provenance_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            _prov_text = ""
        for _hit in _abs_hits(_prov_text):
            errors.append(_err("abs_path_forbidden", "provenance.json", f"含绝对路径形文本: {_hit}"))
    if not (release_dir / "reports").is_dir():
        errors.append(_err("reports_missing", str(release_dir / "reports"), "reports/ 目录缺失"))

    # ---- 模块与资产 ---------------------------------------------------------
    manifest_modules = manifest.get("modules") or {}
    if not isinstance(manifest_modules, dict) or not manifest_modules:
        errors.append(_err("manifest_invalid", "manifest.json", "modules 须为非空对象"))
        manifest_modules = {}
    manifest_assets = manifest.get("assets") or {}
    if not isinstance(manifest_assets, dict):
        errors.append(_err("manifest_invalid", "manifest.json", "assets 须为对象"))
        manifest_assets = {}

    modules_root = release_dir / "modules"
    disk_modules: set[str] = set()
    if modules_root.is_dir():
        disk_modules = {d.name for d in modules_root.iterdir() if d.is_dir()}
    for mid in sorted(set(manifest_modules) - disk_modules):
        errors.append(_err("module_missing", f"modules/{mid}", "manifest 登记的模块目录缺失"))
    for mid in sorted(disk_modules - set(manifest_modules)):
        errors.append(_err("module_unlisted", f"modules/{mid}", "磁盘上的模块未登记进 manifest"))

    catalog_entries: dict[str, dict] = {}
    for entry in catalog.get("modules") or []:
        if isinstance(entry, dict) and entry.get("module_id"):
            catalog_entries[str(entry["module_id"])] = entry
    if catalog and set(catalog_entries) != set(manifest_modules):
        errors.append(
            _err("catalog_mismatch", "catalog.json",
                 f"catalog 与 manifest 模块集合不一致: catalog={sorted(catalog_entries)} manifest={sorted(manifest_modules)}")
        )

    schema_validator = _load_module_schema()
    if schema_validator is None:
        warnings.append(_err("schema_unavailable", "schemas/distill-module.schema.json", "模块 Schema 不可用，仅做结构校验"))

    text_files_to_scan: list[tuple[str, str]] = []
    for mid in sorted(manifest_modules):
        entry = manifest_modules[mid] if isinstance(manifest_modules[mid], dict) else {}
        module_dir = modules_root / mid
        parsed: dict[str, object] = {}
        texts_by_name: dict[str, str] = {}
        for name, hash_field in (("meta.json", "meta_sha256"), ("body.md", "body_sha256"), ("visual.json", "visual_sha256")):
            fpath = module_dir / name
            rel = f"modules/{mid}/{name}"
            if not fpath.is_file():
                errors.append(_err("module_file_missing", rel, "模块文件缺失"))
                continue
            expected = entry.get(hash_field)
            if not isinstance(expected, str) or not _SHA256_RE.match(expected):
                errors.append(_err("manifest_invalid", "manifest.json", f"{mid} 缺少合法 {hash_field}"))
            elif _sha256_file(fpath) != expected:
                errors.append(_err("hash_mismatch", rel, f"{mid} 的 {name} 哈希与 manifest 不一致"))
            try:
                text = fpath.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                errors.append(_err("file_unreadable", rel, str(exc)))
                continue
            texts_by_name[name] = text
            text_files_to_scan.append((rel, text))
            if name.endswith(".json"):
                try:
                    parsed[name] = json.loads(text)
                except json.JSONDecodeError as exc:
                    errors.append(_err("json_invalid", rel, str(exc)))
        meta = parsed.get("meta.json")
        visual = parsed.get("visual.json")
        block_texts: dict[str, str] | None = None
        if "body.md" in texts_by_name:
            try:
                block_texts = parse_body_markdown(texts_by_name["body.md"])
            except ModuleDistillError as exc:
                errors.append(_err("body_invalid", f"modules/{mid}/body.md", str(exc)))
        if isinstance(meta, dict):
            if str(meta.get("module_id") or "") != mid:
                errors.append(_err("module_id_mismatch", f"modules/{mid}/meta.json", "meta.module_id 与目录不一致"))
            if schema_validator is not None:
                for schema_err in sorted(schema_validator.iter_errors(meta), key=lambda e: list(e.absolute_path)):
                    errors.append(_err("schema_invalid", f"modules/{mid}/meta.json", schema_err.message))
            if block_texts is not None:
                recorded = {e["detail"] for e in errors if e["path"] == f"modules/{mid}/meta.json"}
                for detail in validate_module(meta, block_texts):
                    errors.append(_err("module_invalid", f"modules/{mid}/meta.json", detail))
                    recorded.add(detail)
                for blocker in reusable_blockers(meta, block_texts):
                    if blocker not in recorded:
                        errors.append(_err("module_not_reusable", f"modules/{mid}/meta.json", blocker))
            if isinstance(visual, dict):
                meta_visual = meta.get("visual") or {}
                if visual.get("module_id") != mid or visual.get("layout") != meta_visual.get("layout") or list(
                    visual.get("blocks") or []
                ) != list(meta_visual.get("blocks") or []):
                    errors.append(
                        _err("visual_mismatch", f"modules/{mid}/visual.json", "visual.json 与 meta.visual 不一致")
                    )
            if package_kind == "public_synthetic":
                for sid in sorted(set(_collect_source_ids(meta))):
                    if not _SYNTHETIC_SOURCE_RE.match(sid):
                        errors.append(
                            _err("public_private_source_id", f"modules/{mid}/meta.json",
                                 f"公开合成包只允许匿名 dst- 来源 ID: {sid}")
                        )
                note = str((meta.get("review") or {}).get("note") or "")
                if "私有" in note:
                    errors.append(
                        _err("public_private_marker", f"modules/{mid}/meta.json", "公开合成包复核批注含私有标记: 私有")
                    )

    for rel, info in sorted(manifest_assets.items()):
        safe = _safe_rel_posix(rel)
        if safe is None or not safe.startswith("assets/"):
            errors.append(_err("asset_path_unsafe", rel, "资产路径不安全或不在 assets/ 下"))
            continue
        fpath = release_dir / safe
        if not fpath.is_file():
            errors.append(_err("asset_missing", rel, "manifest 登记的资产缺失"))
            continue
        expected = info.get("sha256") if isinstance(info, dict) else None
        if not isinstance(expected, str) or _sha256_file(fpath) != expected:
            errors.append(_err("asset_hash_mismatch", rel, "资产哈希与 manifest 不一致"))
        if isinstance(info, dict) and info.get("size") is not None and fpath.stat().st_size != info["size"]:
            errors.append(_err("asset_size_mismatch", rel, "资产大小与 manifest 不一致"))
        if package_kind == "public_synthetic":
            errors.append(_err("public_asset_forbidden", rel, "公开合成包 v1 拒绝一切二进制资产"))
        if Path(rel).suffix.lower() in _ASSET_TEXT_SUFFIXES and fpath.is_file():
            try:
                text_files_to_scan.append((rel, fpath.read_text(encoding="utf-8")))
            except (OSError, UnicodeDecodeError):
                pass

    assets_root = release_dir / "assets"
    if assets_root.is_dir():
        for dirpath, _d, filenames in os.walk(assets_root):
            for name in filenames:
                rel = (Path(dirpath) / name).relative_to(release_dir).as_posix()
                if rel not in manifest_assets:
                    errors.append(_err("asset_unlisted", rel, "磁盘上的资产未登记进 manifest"))

    # ---- 自足扫描与公开包扫描 ----------------------------------------------
    allowed_assets = set(manifest_assets)
    for rel, text in text_files_to_scan:
        for hit in _abs_hits(text):
            errors.append(_err("abs_path_forbidden", rel, f"含绝对路径形文本: {hit}"))
        for target_ref in _external_refs(text):
            if _ref_is_external(target_ref, allowed_assets):
                errors.append(
                    _err("external_reference", rel, f"外部图片/资源引用不随包发布: {target_ref[:80]}")
                )
        if package_kind == "public_synthetic":
            errors.extend(_public_text_errors(rel, text))

    if package_kind == "public_synthetic" and provenance_path.is_file():
        prov_text = provenance_path.read_text(encoding="utf-8", errors="ignore")
        errors.extend(_public_text_errors("provenance.json", prov_text))
        prov_doc, _errs = _load_json(provenance_path)
        if isinstance(prov_doc, dict):
            if prov_doc.get("synthetic") is not True:
                errors.append(
                    _err("public_provenance_not_synthetic", "provenance.json",
                         "公开合成包的 provenance 必须声明 synthetic=true")
                )
            for sid in sorted(set(_collect_source_ids(prov_doc))):
                if not _SYNTHETIC_SOURCE_RE.match(sid):
                    errors.append(
                        _err("public_private_source_id", "provenance.json",
                             f"公开合成包只允许匿名 dst- 来源 ID: {sid}")
                    )

    # ---- 撤销隔离 ------------------------------------------------------------
    try:
        records = _read_revocation_records(library, release_dir)
    except PackageError as exc:
        errors.append(_err(exc.code, "revocations.json", str(exc)))
        return report(package_version, package_kind)
    revoked = {str(r["module_id"]) for r in records}
    available = _available_ids(list(catalog_entries.values()), revoked) if catalog_entries else []
    catalog_available = catalog.get("available_module_ids")
    if isinstance(catalog_available, list):
        stale = sorted(set(str(x) for x in catalog_available) & revoked)
        if stale:
            errors.append(
                _err("revoked_module_available", "catalog.json",
                     f"已被撤销的模块仍在可用目录中: {stale}（需隔离重算目录）")
            )
        available = [mid for mid in available if mid not in stale]
    manifest_revoked = manifest.get("revoked_modules")
    if isinstance(manifest_revoked, list) and revoked - {str(x) for x in manifest_revoked}:
        warnings.append(
            _err("revocation_not_in_snapshot", "manifest.json",
                 "库级撤销尚未同步到该发布版快照（可用目录已按库级清单隔离）")
        )

    result = report(package_version, package_kind)
    result["modules"] = {
        mid: {
            "status": (manifest_modules.get(mid) or {}).get("status")
            if isinstance(manifest_modules.get(mid), dict) else None,
            "version": (manifest_modules.get(mid) or {}).get("version")
            if isinstance(manifest_modules.get(mid), dict) else None,
        }
        for mid in sorted(manifest_modules)
    }
    result["assets"] = {rel: manifest_assets[rel] for rel in sorted(manifest_assets)}
    result["available_module_ids"] = available
    result["revoked_module_ids"] = sorted(revoked)
    result["parent_version"] = manifest.get("parent_version")
    result["created_at"] = manifest.get("created_at")
    return result


def validate_release(path: Path | str) -> dict:
    """校验一个发布目录（或库根经 ``current.json`` 指向的发布版）。

    逐项报告：manifest/catalog/provenance 与各模块、资产的哈希，模块结构
    与 ``reusable`` 阻断，body/meta/visual 一致性，绝对路径、符号链接、
    外部引用，公开合成包私有内容扫描，以及撤销隔离状态。损坏或缺失
    汇总在 ``errors`` 中，不静默通过。
    """
    library, release_dir, _current, errors = _resolve_release(path)
    if release_dir is None:
        return {
            "ok": False,
            "package_version": None,
            "package_kind": None,
            "release_dir": str(Path(path)),
            "errors": errors or [_err("release_invalid", str(path), "无法定位发布目录")],
            "warnings": [],
            "modules": {},
            "assets": {},
            "available_module_ids": [],
            "revoked_module_ids": [],
        }
    if errors:
        base = _validate_release_dir(release_dir, library)
        base["errors"] = errors + base["errors"]
        base["ok"] = False
        return base
    return _validate_release_dir(release_dir, library)


def _archive_stamp() -> tuple[int, int, int, int, int, int]:
    return (1980, 1, 1, 0, 0, 0)


def _write_zip(release_dir: Path, out: Path) -> list[str]:
    names: list[str] = []
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for dirpath, dirnames, filenames in os.walk(release_dir):
            dirnames.sort()
            for name in sorted(filenames):
                src = Path(dirpath) / name
                arcname = src.relative_to(release_dir).as_posix()
                info = zipfile.ZipInfo(arcname, date_time=_archive_stamp())
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                zf.writestr(info, src.read_bytes())
                names.append(arcname)
    return sorted(names)


def _write_tar(release_dir: Path, out: Path) -> list[str]:
    names: list[str] = []
    with tarfile.open(out, "w:gz") as tf:
        for dirpath, dirnames, filenames in os.walk(release_dir):
            dirnames.sort()
            for name in sorted(filenames):
                src = Path(dirpath) / name
                arcname = src.relative_to(release_dir).as_posix()
                info = tf.gettarinfo(str(src), arcname)
                with src.open("rb") as fh:
                    tf.addfile(info, fh)
                names.append(arcname)
    return sorted(names)


def export_release(
    source: Path | str,
    out: Path | str,
    *,
    archive_format: str | None = None,
) -> dict:
    """导出发布版：目录拷贝，或按后缀写 ``.zip`` / ``.tar.gz`` 归档。

    导出前先完整校验源发布版；目标已存在时拒绝（不覆盖）。归档成员为
    包内相对路径并按文件名排序，zip 条目时间戳固定以便复现。
    """
    library, release_dir, _current, errors = _resolve_release(source)
    if release_dir is None:
        raise PackageError("release_invalid", "无法定位要导出的发布目录", {"errors": errors})
    report = _validate_release_dir(release_dir, library)
    if not report["ok"]:
        raise PackageError(
            "release_invalid", "源发布版校验未通过，拒绝导出",
            {"errors": report["errors"]},
        )
    out = Path(out).expanduser()
    if _lexists(out):
        raise PackageError("export_exists", f"导出目标已存在，拒绝覆盖: {out}", {"path": str(out)})
    fmt = archive_format
    if fmt is None:
        suffixes = "".join(out.suffixes).lower()
        if out.suffix.lower() == ".zip":
            fmt = "zip"
        elif suffixes.endswith(".tar.gz") or out.suffix.lower() == ".tgz":
            fmt = "tar"
        else:
            fmt = "directory"
    if fmt not in ("zip", "tar", "directory"):
        raise PackageError("archive_format_invalid", f"未知导出格式: {fmt}", {"format": fmt})
    out.parent.mkdir(parents=True, exist_ok=True)
    files: list[str] = []
    archive_sha256 = None
    if fmt == "directory":
        tmp_dir = Path(tempfile.mkdtemp(prefix=f".export-{release_dir.name}-", dir=str(out.parent)))
        try:
            shutil.copytree(release_dir, tmp_dir, dirs_exist_ok=True)
            tmp_dir.rename(out)
        except BaseException:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise
        files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    else:
        tmp_file = out.parent / f".{out.name}.tmp-{uuid.uuid4().hex[:8]}"
        try:
            files = _write_zip(release_dir, tmp_file) if fmt == "zip" else _write_tar(release_dir, tmp_file)
            tmp_file.replace(out)
        except BaseException:
            try:
                tmp_file.unlink()
            except OSError:
                pass
            raise
        archive_sha256 = _sha256_file(out)
    total_bytes = (
        sum((out / rel).stat().st_size for rel in files)
        if fmt == "directory"
        else (out.stat().st_size if out.is_file() else 0)
    )
    return {
        "ok": True,
        "format": fmt,
        "package_version": report["package_version"],
        "package_kind": report["package_kind"],
        "out": str(out),
        "file_count": len(files),
        "files": files,
        "total_bytes": total_bytes,
        "archive_sha256": archive_sha256,
    }


def _extract_zip_safely(archive: Path, dest: Path, limits: dict) -> list[str]:
    names: list[str] = []
    try:
        zf = zipfile.ZipFile(archive)
    except (OSError, zipfile.BadZipFile) as exc:
        raise PackageError("archive_invalid", f"归档不可读: {exc}", {"path": str(archive)})
    with zf:
        infos = zf.infolist()
        if len(infos) > limits["max_members"]:
            raise PackageError(
                "archive_too_many_members", f"归档成员数超过上限 {limits['max_members']}",
                {"count": len(infos)},
            )
        total = sum(info.file_size for info in infos)
        # R1.10：info.file_size 可伪造，以下仅为预检（声明体积超限
        # 快速拒绝）；实际展开以流式实时累加为准（见循环内 total_actual）。
        total_actual = 0
        if total > limits["max_total_bytes"]:
            raise PackageError(
                "archive_too_large", f"归档展开体积超过上限 {limits['max_total_bytes']}",
                {"bytes": total},
            )
        for info in infos:
            if info.file_size > limits["max_member_bytes"]:
                raise PackageError(
                    "archive_member_too_large", f"归档成员 {info.filename} 超过单文件上限",
                    {"member": info.filename, "bytes": info.file_size},
                )
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise PackageError(
                    "archive_symlink_forbidden", f"归档成员是符号链接: {info.filename}",
                    {"member": info.filename},
                )
            safe = _safe_rel_posix(info.filename.rstrip("/"))
            if safe is None:
                raise PackageError(
                    "archive_path_unsafe", f"归档成员路径不安全: {info.filename}",
                    {"member": info.filename},
                )
            target = dest / safe
            if info.is_dir() or info.filename.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            # R1.10：禁止信任可伪造的 info.file_size 后全量读入内存。
            # 分块流式写入并实时累加单成员与全局实际字节，超限立即
            # 中止并删除部分写入文件（防 Zip Bomb 内存绕过）。
            member_bytes = 0
            try:
                with zf.open(info) as src, target.open("wb") as dst:
                    while True:
                        chunk = src.read(64 * 1024)
                        if not chunk:
                            break
                        member_bytes += len(chunk)
                        total_actual += len(chunk)
                        if member_bytes > limits["max_member_bytes"]:
                            raise PackageError(
                                "archive_member_too_large",
                                f"归档成员实际体积超过上限: {info.filename}",
                                {"member": info.filename, "bytes": member_bytes},
                            )
                        if total_actual > limits["max_total_bytes"]:
                            raise PackageError(
                                "archive_too_large",
                                f"归档实际展开体积超过上限 {limits['max_total_bytes']}",
                                {"bytes": total_actual},
                            )
                        dst.write(chunk)
            except BaseException:
                try:
                    target.unlink()
                except OSError:
                    pass
                raise
            names.append(safe)
    return sorted(names)


def _extract_tar_safely(archive: Path, dest: Path, limits: dict) -> list[str]:
    names: list[str] = []
    try:
        tf = tarfile.open(archive, "r:*")
    except (OSError, tarfile.TarError) as exc:
        raise PackageError("archive_invalid", f"归档不可读: {exc}", {"path": str(archive)})
    with tf:
        try:
            members = tf.getmembers()
        except tarfile.TarError as exc:
            raise PackageError("archive_invalid", f"归档不可读: {exc}", {"path": str(archive)})
        if len(members) > limits["max_members"]:
            raise PackageError(
                "archive_too_many_members", f"归档成员数超过上限 {limits['max_members']}",
                {"count": len(members)},
            )
        total = sum(m.size for m in members if m.isfile())
        if total > limits["max_total_bytes"]:
            raise PackageError(
                "archive_too_large", f"归档展开体积超过上限 {limits['max_total_bytes']}",
                {"bytes": total},
            )
        for member in members:
            if member.issym() or member.islnk():
                raise PackageError(
                    "archive_symlink_forbidden", f"归档成员是符号/硬链接: {member.name}",
                    {"member": member.name},
                )
            if not (member.isfile() or member.isdir()):
                raise PackageError(
                    "archive_member_invalid", f"归档成员类型不允许: {member.name}",
                    {"member": member.name},
                )
            if member.size > limits["max_member_bytes"]:
                raise PackageError(
                    "archive_member_too_large", f"归档成员 {member.name} 超过单文件上限",
                    {"member": member.name, "bytes": member.size},
                )
            safe = _safe_rel_posix(member.name.rstrip("/"))
            if safe is None:
                raise PackageError(
                    "archive_path_unsafe", f"归档成员路径不安全: {member.name}",
                    {"member": member.name},
                )
            target = dest / safe
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            source = tf.extractfile(member)
            if source is None:
                raise PackageError(
                    "archive_invalid", f"归档成员不可读: {member.name}", {"member": member.name}
                )
            data = source.read()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            names.append(safe)
    return sorted(names)


def _locate_release_in_staging(staging: Path) -> Path:
    if (staging / "manifest.json").is_file():
        return staging
    children = [p for p in staging.iterdir() if p.is_dir()]
    manifests = [p for p in children if (p / "manifest.json").is_file()]
    if len(manifests) == 1:
        return manifests[0]
    raise PackageError(
        "archive_layout_invalid", "归档中未找到唯一的发布目录（缺 manifest.json）",
        {"path": str(staging)},
    )


def import_release(
    source: Path | str,
    dest: Path | str,
    *,
    expected_kind: str | None = None,
    max_members: int = MAX_ARCHIVE_MEMBERS,
    max_total_bytes: int = MAX_ARCHIVE_TOTAL_BYTES,
    max_member_bytes: int = MAX_ARCHIVE_MEMBER_BYTES,
) -> dict:
    """导入发布版到私有库 ``<dest>/releases/<版本>``（不移动当前指针）。

    ``source`` 可为发布目录、库根（经当前指针）或 ``.zip``/``.tar.gz``
    归档。归档解压限制成员路径/数量/体积并拒绝符号链接；导入后对
    manifest 与各模块/资产哈希复核，校验通过才原子发布到库中，
    版本已存在或校验失败时库内容保持不变（不覆盖旧版）。
    """
    if expected_kind is not None and expected_kind not in PACKAGE_KINDS:
        raise PackageError(
            "package_kind_invalid", f"未知期望包类型: {expected_kind!r}", {"package_kind": expected_kind}
        )
    src = Path(source).expanduser()
    # R1.11：同样在未 resolve 的词法路径上查链接（先 resolve 恒查不到）。
    library_lexical = Path(dest).expanduser()
    if not library_lexical.is_absolute():
        library_lexical = Path.cwd() / library_lexical
    if is_link_or_junction(library_lexical):
        raise PackageError("symlink_forbidden", f"导入目标库本身是符号链接: {library_lexical}")
    library = library_lexical.resolve()
    if not src.exists():
        raise PackageError("source_missing", f"导入源不存在: {src}", {"path": str(src)})
    limits = {
        "max_members": max_members,
        "max_total_bytes": max_total_bytes,
        "max_member_bytes": max_member_bytes,
    }
    dest_existed = library.is_dir()
    library.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".import-", dir=str(library)))
    published: Path | None = None
    try:
        suffixes = "".join(src.suffixes).lower()
        if src.is_file() and (src.suffix.lower() == ".zip" or suffixes.endswith(".tar.gz") or src.suffix.lower() == ".tgz"):
            extract_root = staging / "extracted"
            extract_root.mkdir(parents=True, exist_ok=True)
            if src.suffix.lower() == ".zip":
                _extract_zip_safely(src, extract_root, limits)
            else:
                _extract_tar_safely(src, extract_root, limits)
            candidate = _locate_release_in_staging(extract_root)
        elif src.is_dir():
            _lib, release_dir, _cur, resolve_errors = _resolve_release(src)
            if release_dir is None:
                raise PackageError("release_invalid", "导入源无法定位发布目录", {"errors": resolve_errors})
            candidate_root = staging / "candidate"
            shutil.copytree(release_dir, candidate_root, symlinks=True)
            candidate = candidate_root
        else:
            raise PackageError("source_invalid", f"导入源既不是目录也不是支持的归档: {src}")

        manifest, man_errs = _load_json(candidate / "manifest.json")
        if man_errs or not isinstance(manifest, dict):
            raise PackageError("manifest_invalid", "候选包 manifest.json 不可读", {"errors": man_errs})
        version = str(manifest.get("package_version") or manifest.get("version") or "")
        kind = manifest.get("package_kind")
        if not _VERSION_RE.match(version):
            raise PackageError("manifest_invalid", f"候选包版本号不合法: {version!r}")
        if expected_kind is not None and kind != expected_kind:
            raise PackageError(
                "kind_mismatch",
                f"候选包类型为 {kind!r}，与期望 {expected_kind!r} 不符，拒绝导入（不得以样例填充）",
                {"package_kind": kind, "expected_kind": expected_kind},
            )

        standalone = _validate_release_dir(candidate, None)
        if not standalone["ok"]:
            raise PackageError(
                "import_validation_failed", "候选包校验未通过，拒绝导入（库内容未变）",
                {"errors": standalone["errors"]},
            )

        # 应用库级撤销清单（只隔离目录可用性，不改模块/资产哈希）。
        library_records = _read_revocation_records(library, None)
        library_revoked = {str(r["module_id"]) for r in library_records}
        candidate_revoked = _revoked_ids(None, candidate)
        newly_applied = sorted(library_revoked - candidate_revoked)
        if library_revoked:
            _write_revocation_records(None, candidate, _read_revocation_records(library, candidate))
            _apply_revocations(candidate, library_revoked)
        final = _validate_release_dir(candidate, library)
        if not final["ok"]:
            raise PackageError(
                "import_validation_failed", "应用库级撤销后校验未通过，拒绝导入",
                {"errors": final["errors"]},
            )

        target = library / "releases" / version
        (library / "releases").mkdir(parents=True, exist_ok=True)
        if _lexists(target):
            raise PackageError(
                "release_exists", f"发布版本已存在，拒绝重复导入: {version}（保留旧版）",
                {"version": version},
            )
        candidate.rename(target)
        published = target
        file_count = sum(1 for p in target.rglob("*") if p.is_file())
        return {
            "ok": True,
            "package_version": version,
            "package_kind": kind,
            "release_dir": str(target),
            "applied_revocations": newly_applied,
            "file_count": file_count,
        }
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        if published is None and not dest_existed:
            # 失败时只移除自己新建的空库目录，不删任何已有内容。
            for empty in (library / "releases", library):
                try:
                    empty.rmdir()
                except OSError:
                    pass
        raise
    finally:
        if published is not None:
            shutil.rmtree(staging, ignore_errors=True)


def revoke_module(
    release: Path | str,
    module_id: str,
    reason: str,
    *,
    projects=None,
    revoked_at: str | None = None,
) -> dict:
    """撤销一个模块并登记撤销清单；被撤销模块退出可用目录与检索索引。

    ``release`` 可为发布目录或库根（经当前指针）。撤销记录写入库级
    ``revocations.json``（若有库）与发布版快照，并重算该发布版的
    ``catalog.json`` 可用清单（模块/资产哈希不变）；报告文件写入
    ``reports/revocation-<模块>.json``。``projects`` 为项目锁定清单
    （dict 或 JSON 文件路径列表），报告列出受影响项目。
    """
    if not str(reason or "").strip():
        raise PackageError("revocation_reason_required", "撤销必须登记原因", {"module_id": module_id})
    if _abs_hits(str(reason)):
        raise PackageError("revocation_reason_invalid", "撤销原因含绝对路径形文本，拒绝登记")
    library, release_dir, _cur, errors = _resolve_release(release)
    if release_dir is None:
        raise PackageError("release_invalid", "无法定位要撤销的发布目录", {"errors": errors})
    report = _validate_release_dir(release_dir, library)
    # R2.2.6：前置校验失败时禁止继续改写撤销清单/catalog/manifest，
    # 否则损坏的发布版会被部分撤销而留下不一致半成品。
    if not report.get("ok"):
        raise PackageError(
            "release_invalid",
            "发布目录校验失败，拒绝撤销改写",
            {"errors": report.get("errors") or []},
        )
    manifest, _errs = _load_json(release_dir / "manifest.json")
    known = set((manifest.get("modules") or {}).keys()) if isinstance(manifest, dict) else set()
    if module_id not in known:
        raise PackageError(
            "module_not_found", f"发布版中不存在模块: {module_id}",
            {"module_id": module_id, "known": sorted(known)},
        )
    catalog_doc, _cerrs = _load_json(release_dir / "catalog.json")
    entries = [
        e for e in (catalog_doc.get("modules") or []) if isinstance(e, dict)
    ] if isinstance(catalog_doc, dict) else []
    affected_modules = _affected_modules(entries, str(module_id))
    release_version = str(manifest.get("package_version") or "") if isinstance(manifest, dict) else ""
    affected_projects = _affected_projects(projects, str(module_id), release_version)

    records = _read_revocation_records(library, release_dir)
    existing = next((r for r in records if str(r.get("module_id")) == str(module_id)), None)
    already = existing is not None
    when = (
        str(existing["revoked_at"]) if already and existing.get("revoked_at")
        else (revoked_at or _now_iso())
    )
    if not already:
        records.append(
            {
                "module_id": str(module_id),
                "reason": str(reason),
                "revoked_at": when,
                "release_version": release_version,
            }
        )
        records.sort(key=lambda r: str(r.get("module_id")))
    # R2.2.6：多文件改写前备份原字节，异常时回滚到改写前状态，
    # 避免撤销清单/catalog/manifest 半更新的不一致状态。
    _backup_files = [
        p for p in (
            (library / "revocations.json") if library else None,
            release_dir / "revocations.json",
            release_dir / "catalog.json",
            release_dir / "manifest.json",
        ) if p is not None
    ]
    _backup_bytes: dict[Path, bytes | None] = {}
    for _p in _backup_files:
        try:
            _backup_bytes[_p] = _p.read_bytes() if _p.is_file() else None
        except OSError:
            try:
                _backup_bytes[_p] = _p.read_bytes()
            except OSError:
                _backup_bytes[_p] = None
    try:
        _write_revocation_records(library, release_dir, records)
        revoked = {str(r["module_id"]) for r in records}
        _apply_revocations(release_dir, revoked)
    except BaseException:
        for _p, _data in _backup_bytes.items():
            try:
                if _data is None:
                    _p.unlink(missing_ok=True)
                else:
                    _atomic_write_bytes(_p, _data)
            except OSError:
                pass
        raise

    available = _available_ids(entries, revoked)
    revocation_report = {
        "ok": True,
        "module_id": str(module_id),
        "reason": str(existing["reason"]) if already else str(reason),
        "revoked_at": when,
        "release_version": release_version,
        "already_revoked": already,
        "affected_modules": affected_modules,
        "affected_projects": affected_projects,
        "available_module_ids": available,
    }
    report_dir = release_dir / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(report_dir / f"revocation-{module_id}.json", revocation_report)
    revocation_report["release_dir"] = str(release_dir)
    revocation_report["library_dir"] = str(library) if library else None
    revocation_report["validation_ok_before"] = report["ok"]
    return revocation_report


def rollback_release(
    current: Path | str,
    target_version: str,
    *,
    projects=None,
) -> dict:
    """把 ``current.json`` 指针回退到目标版本，并应用库级撤销清单。

    回退校验目标发布版；校验失败保持指针不变。回退后目标版本的可用
    目录按库级累计撤销清单隔离，被撤销模块不会因回退重新启用；
    ``current.json`` 中非管理字段（旧项目锁定信息、模板版本锁定等）
    原样保留到新指针中。
    """
    library, current_doc, errors = _resolve_library(current)
    if library is None:
        raise PackageError("library_invalid", "无法定位私有库根", {"errors": errors})
    current_path = library / "current.json"
    if not current_path.is_file():
        raise PackageError("current_missing", "库根缺少 current.json 当前指针", {"path": str(current_path)})
    old_doc, old_errs = _load_json(current_path)
    if old_errs or not isinstance(old_doc, dict):
        raise PackageError("current_invalid", "current.json 不可读，拒绝回退", {"errors": old_errs})
    from_version = str(old_doc.get("package_version") or old_doc.get("version") or "")
    if _is_link(current_path):
        raise PackageError("symlink_forbidden", "当前版本指针不允许链接")
    releases = library / "releases"
    if _is_link(releases) or releases.resolve() != releases:
        raise PackageError("symlink_forbidden", "发布版本根目录不允许链接")

    def version_dir(version: str) -> Path:
        if not isinstance(version, str) or not _VERSION_RE.fullmatch(version) or version.endswith("."):
            raise PackageError("version_invalid", "回退只接受单段合法版本号")
        path = releases / version
        if _is_link(path) or path.resolve() != path:
            raise PackageError("symlink_forbidden", "发布版本目录不允许链接")
        return path

    target = version_dir(target_version)
    if not target.is_dir():
        raise PackageError(
            "release_not_found", f"目标发布版本不存在: {target_version}（当前指针未变）",
            {"target_version": target_version},
        )
    # 先验证原始快照（旧版可能尚未应用库级撤销），防止重算哈希掩盖损坏。
    original = _validate_release_dir(target)
    if not original["ok"] or original["package_version"] != target_version:
        raise PackageError(
            "rollback_validation_failed", "目标发布版校验失败，未写入任何变更",
            {"errors": original["errors"]},
        )
    records = _read_revocation_records(library, target)
    revoked = {r["module_id"] for r in records}
    # 累计清单若被移走或清空，当前快照里的撤销记录也必须继续生效。
    if from_version and from_version != target_version:
        active = version_dir(from_version)
        if active.is_dir() and _revoked_ids(None, active) - revoked:
            raise PackageError("revocation_invalid", "累计清单缺少当前版本的撤销记录，拒绝回退")
    extras = {
        k: copy.deepcopy(v) for k, v in old_doc.items() if k not in _CURRENT_MANAGED_KEYS
    }
    new_doc = {
        "format_version": FORMAT_VERSION,
        "version": target_version,
        "package_version": target_version,
        "release": f"releases/{target_version}",
        "package_kind": original["package_kind"],
        "parent_version": original["parent_version"],
        "previous_version": from_version or None,
        "updated_at": _now_iso(),
        "applied_revocations": sorted(revoked),
        "rolled_back_from": from_version,
    }
    new_doc.update(extras)
    affected: list[dict] = []
    if projects:
        for mid in sorted(revoked):
            affected.extend(_affected_projects(projects, mid, target_version))
    # 只在撤销范围变化时更新目标。指针最后提交，异常时恢复全部已改写的快照。
    changed = revoked != set(original["revoked_module_ids"])
    report = original
    originals: dict[Path, bytes] = {}
    try:
        if changed:
            originals = {
                (target / name): (target / name).read_bytes()
                for name in ("revocations.json", "catalog.json", "manifest.json")
            }
            _write_revocation_records(None, target, records)
            _apply_revocations(target, revoked)
            report = _validate_release_dir(target, library)
            if not report["ok"]:
                raise PackageError(
                    "rollback_validation_failed", "应用撤销后目标发布版校验失败",
                    {"errors": report["errors"]},
                )
        if target_version != from_version:
            _atomic_write_json(current_path, new_doc)
    except BaseException:
        for path, data in originals.items():
            if path.read_bytes() != data:
                _atomic_write_bytes(path, data)
        raise
    return {
        "ok": True,
        "rolled_back": target_version != from_version,
        "from_version": from_version,
        "target_version": target_version,
        "applied_revocations": sorted(revoked),
        "revoked_excluded": sorted(revoked),
        "available_module_ids": report["available_module_ids"],
        "preserved_keys": sorted(extras),
        "affected_projects": affected,
        "current_path": str(current_path),
    }


def rebuild_catalog(release: Path | str, *, write: bool = False) -> dict:
    """离线重建目录与检索索引：只读包内 meta/body/visual，不读原工作区、不联网。

    返回 ``{catalog_version, package_version, package_kind, modules,
    available_module_ids, revoked_module_ids, search_index}``。
    ``search_index`` 按可用模块建倒排词表（主题、参数键/标签与正文拉丁
    词元）。``write=True`` 时把重算后的 ``catalog.json`` 写回发布目录
    并同步 manifest 的 catalog 哈希（模块/资产哈希不变）。
    """
    library, release_dir, _cur, errors = _resolve_release(release)
    if release_dir is None:
        raise PackageError("release_invalid", "无法定位发布目录", {"errors": errors})
    manifest, _merrs = _load_json(release_dir / "manifest.json")
    package_version = manifest.get("package_version") if isinstance(manifest, dict) else None
    package_kind = manifest.get("package_kind") if isinstance(manifest, dict) else None

    problems: list[dict] = []
    entries: list[dict] = []
    metas: dict[str, dict] = {}
    texts_by_module: dict[str, dict[str, str]] = {}
    modules_root = release_dir / "modules"
    if not modules_root.is_dir():
        raise PackageError(
            "catalog_rebuild_failed", "发布目录缺少 modules/，无法重建目录",
            {"path": str(modules_root)},
        )
    for module_dir in sorted((d for d in modules_root.iterdir() if d.is_dir()), key=lambda d: d.name):
        mid = module_dir.name
        try:
            meta = json.loads((module_dir / "meta.json").read_text(encoding="utf-8"))
            visual = json.loads((module_dir / "visual.json").read_text(encoding="utf-8"))
            body_text = (module_dir / "body.md").read_text(encoding="utf-8")
            block_texts = parse_body_markdown(body_text)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ModuleDistillError) as exc:
            problems.append(_err("module_unreadable", f"modules/{mid}", str(exc)))
            continue
        if not isinstance(meta, dict):
            problems.append(_err("module_unreadable", f"modules/{mid}/meta.json", "meta 顶层须为对象"))
            continue
        meta_visual = meta.get("visual") or {}
        if (
            not isinstance(visual, dict)
            or visual.get("module_id") != mid
            or visual.get("layout") != meta_visual.get("layout")
            or list(visual.get("blocks") or []) != list(meta_visual.get("blocks") or [])
        ):
            problems.append(_err("visual_mismatch", f"modules/{mid}/visual.json", "visual.json 与 meta.visual 不一致"))
            continue
        metas[mid] = meta
        texts_by_module[mid] = block_texts
        entries.append(_catalog_entry(meta))
    if problems:
        raise PackageError(
            "catalog_rebuild_failed", "包内模块不可读，拒绝输出半套目录",
            {"errors": problems},
        )
    entries.sort(key=lambda e: str(e.get("module_id")))
    revoked = _revoked_ids(library, release_dir)
    if isinstance(manifest, dict) and isinstance(manifest.get("revoked_modules"), list):
        revoked |= {str(x) for x in manifest["revoked_modules"]}
    available = _available_ids(entries, revoked)
    search_index = {
        mid: {
            "topics": list(metas[mid].get("topics") or []),
            "parameter_keys": [p.get("key") for p in metas[mid].get("parameters") or [] if isinstance(p, dict)],
            "blocks": sorted(texts_by_module[mid]),
            "terms": _search_terms(metas[mid], texts_by_module[mid]),
        }
        for mid in available
    }
    catalog_doc = {
        "catalog_version": "1.0.0",
        "package_version": package_version,
        "package_kind": package_kind,
        "modules": entries,
        "available_module_ids": available,
        "revoked_module_ids": sorted(revoked),
    }
    if write:
        catalog_bytes = _dumps(catalog_doc)
        _atomic_write_bytes(release_dir / "catalog.json", catalog_bytes)
        if isinstance(manifest, dict):
            manifest = dict(manifest)
            manifest["catalog_sha256"] = _sha256_bytes(catalog_bytes)
            manifest["revoked_modules"] = sorted(revoked)
            _atomic_write_json(release_dir / "manifest.json", manifest)
    return {**catalog_doc, "search_index": search_index}


def package_gap_report(path: Path | str, expected_kind: str = "private") -> dict:
    """报告私有包缺口：缺失或类型不符时只列缺口，绝不用公开样例填充。

    ``path`` 可为库根、``current.json`` 或发布目录。返回的
    ``available_module_ids`` 仅在找到期望类型的包且当前指针一致时非空；
    存在公开样例但缺私有包时，缺口中显式注明样例不得替代。
    """
    if expected_kind not in PACKAGE_KINDS:
        raise PackageError(
            "package_kind_invalid", f"未知期望包类型: {expected_kind!r}", {"package_kind": expected_kind}
        )
    p = Path(path).expanduser()
    gaps: list[dict] = []
    found_kinds: list[str] = []
    current_version: str | None = None
    available: list[str] = []

    def _kind_of_release(release_dir: Path) -> str | None:
        doc, errs = _load_json(release_dir / "manifest.json")
        if errs or not isinstance(doc, dict):
            return None
        return doc.get("package_kind") if isinstance(doc.get("package_kind"), str) else None

    if not p.exists():
        gaps.append(
            {"code": f"{expected_kind}_package_missing", "path": str(p),
             "detail": "期望的包路径不存在"}
        )
    elif p.name == "current.json" or (p / "manifest.json").is_file():
        _library, release_dir, current_doc, _errs = _resolve_release(p)
        kind = _kind_of_release(release_dir) if release_dir else None
        if kind:
            found_kinds = [kind]
        if isinstance(current_doc, dict):
            current_version = str(current_doc.get("package_version") or current_doc.get("version") or "") or None
        if kind == expected_kind and release_dir is not None:
            rebuilt = rebuild_catalog(release_dir)
            available = list(rebuilt["available_module_ids"])
            current_version = str(rebuilt.get("package_version") or current_version or "")
        elif kind is None:
            gaps.append({"code": "package_unreadable", "path": str(p), "detail": "包 manifest 不可读"})
        else:
            gaps.append(
                {"code": "package_kind_mismatch", "path": str(p),
                 "detail": f"期望 {expected_kind}，实际 {kind}；公共样例不得填充真实私有项目"}
            )
    elif (p / "releases").is_dir() or (p / "current.json").is_file():
        if (p / "releases").is_dir():
            for release_dir in sorted((p / "releases").iterdir()):
                if release_dir.is_dir():
                    kind = _kind_of_release(release_dir)
                    if kind and kind not in found_kinds:
                        found_kinds.append(kind)
        current_doc = None
        if (p / "current.json").is_file():
            current_doc, _errs = _load_json(p / "current.json")
        if isinstance(current_doc, dict):
            current_version = str(current_doc.get("package_version") or current_doc.get("version") or "") or None
            current_kind = current_doc.get("package_kind")
            if current_kind and current_kind not in found_kinds:
                found_kinds.append(str(current_kind))
            if current_kind != expected_kind:
                gaps.append(
                    {"code": "package_kind_mismatch", "path": str(p),
                     "detail": f"当前指针类型为 {current_kind!r}，期望 {expected_kind}；公共样例不得填充真实私有项目"}
                )
            else:
                release_dir = p / "releases" / str(current_version or "")
                if release_dir.is_dir():
                    available = list(rebuild_catalog(release_dir)["available_module_ids"])
                else:
                    gaps.append(
                        {"code": "current_release_missing", "path": str(release_dir),
                         "detail": "当前指针指向的发布版不存在"}
                    )
    else:
        gaps.append(
            {"code": f"{expected_kind}_package_missing", "path": str(p),
             "detail": "路径既不是库根也不是发布目录"}
        )

    if gaps and "public_synthetic" in found_kinds and expected_kind == "private":
        gaps.append(
            {"code": "public_sample_not_substitute", "path": str(p),
             "detail": "仅发现公共样例包；不得用样例事实填充真实私有项目，应报告缺口并等待私有包"}
        )
    return {
        "ok": not gaps,
        "expected_kind": expected_kind,
        "found_package_kinds": found_kinds,
        "current_version": current_version,
        "available_module_ids": available if not gaps else [],
        "gaps": gaps,
    }


report_package_gap = package_gap_report


__all__ = [
    "COMPAT_RANGE",
    "FORMAT_NAME",
    "FORMAT_VERSION",
    "MAX_ARCHIVE_MEMBER_BYTES",
    "MAX_ARCHIVE_MEMBERS",
    "MAX_ARCHIVE_TOTAL_BYTES",
    "MAX_ASSET_BYTES",
    "PACKAGE_KINDS",
    "READER_VERSION",
    "PackageError",
    "build_release",
    "export_release",
    "import_release",
    "package_gap_report",
    "rebuild_catalog",
    "report_package_gap",
    "revoke_module",
    "rollback_release",
    "validate_release",
]



