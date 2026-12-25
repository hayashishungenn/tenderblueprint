"""S48 能力探测与入口守卫：包内资源定位、私有库只读探测、低负载默认。

通过 ``tenderblueprint.resources`` 定位模板/手册/schema（包内优先、源码
回退，与当前目录无关）。对本机私有库只做只读探测（读 current/manifest
与校验报告，不写入、不联网、不加载模型）；缺库时模板仍可用。
演示入口必须显式标记 ``explicit_demo=True``；真实入口拒绝从候选模块
标题反向构造招标要求。
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from ..resources import PACKAGE_ROOT, resource_root, skill_root

FORMAT_NAME = "tenderblueprint-s48-capability"

_REVERSE_ORIGINS = {
    "candidate_module", "candidate_modules", "module_title",
    "reverse_constructed", "private_drafts", "candidate_title",
}
_ABS_PATH_RE = re.compile(r"[A-Za-z]:[\\/]|\\\\[^\s\"']+|/(?:Users|home|private|var/folders)/|file://", re.IGNORECASE)
_PRIVATE_MARKERS = ("私有批注", "私有备注", "内部专用", "PRIVATE_NOTE", "private-note", "未脱敏")


class SkillEntryError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _skill_version_status(sroot: Path) -> dict:
    """显式暴露 Skill 版本与运行时版本一致性，不再静默忽略漂移。"""
    from .. import __version__ as runtime_version
    from ..resources import _frontmatter_version

    skill_md = sroot / "SKILL.md"
    try:
        text = skill_md.read_text(encoding="utf-8")
    except OSError as exc:
        return {
            "available": False,
            "path": str(sroot),
            "skill_version": None,
            "runtime_version": runtime_version,
            "consistent": False,
            "detail": f"SKILL.md 读取失败: {exc}",
        }
    version = _frontmatter_version(text)
    if version is None:
        return {
            "available": True,
            "path": str(sroot),
            "skill_version": None,
            "runtime_version": runtime_version,
            "consistent": False,
            "detail": "SKILL.md frontmatter 缺少 version 字段",
        }
    consistent = version == runtime_version
    return {
        "available": True,
        "path": str(sroot),
        "skill_version": version,
        "runtime_version": runtime_version,
        "consistent": consistent,
        "detail": "" if consistent else f"Skill 版本 {version} 与运行时版本 {runtime_version} 不一致",
    }


def locate_resources() -> dict:
    result: dict = {}
    for name in ("templates", "schemas", "skills"):
        try:
            root = resource_root(name)
        except FileNotFoundError:
            result[name] = {"available": False, "path": None, "origin": "missing"}
            continue
        packaged = PACKAGE_ROOT / name
        origin = "packaged" if root == packaged else "source"
        result[name] = {"available": True, "path": str(root), "origin": origin}
    try:
        sroot = skill_root(verify_version=False)
        result["skill_root"] = _skill_version_status(sroot)
    except (FileNotFoundError, RuntimeError) as exc:
        result["skill_root"] = {
            "available": False, "path": None, "detail": str(exc),
            "skill_version": None,
            "runtime_version": None,
            "consistent": False,
        }
    return result


def probe_private_library(path: Path | str | None) -> dict:
    """只读探测本机私有库；不写、不联网。缺库不影响模板使用。"""
    if path is None:
        return {
            "status": "not_configured", "read_only": True,
            "available_module_ids": [], "revoked_module_ids": [],
            "template_usable_without_private": True,
        }
    target = Path(path).expanduser()
    if not target.exists():
        return {
            "status": "missing", "read_only": True, "path": str(target),
            "available_module_ids": [], "revoked_module_ids": [],
            "template_usable_without_private": True,
        }
    if not target.is_dir():
        return {
            "status": "unreadable", "read_only": True, "path": str(target),
            "detail": "私有库路径不是目录",
            "available_module_ids": [], "revoked_module_ids": [],
            "template_usable_without_private": True,
        }
    # 结构存在性只读检查，随后用包校验给出可用/撤销清单（校验本身只读）。
    try:
        from ..distill.package import validate_release

        report = validate_release(target)
    except Exception as exc:  # 结构不合法时降级为 degraded，不抛深层异常
        return {
            "status": "degraded", "read_only": True, "path": str(target),
            "detail": str(exc),
            "available_module_ids": [], "revoked_module_ids": [],
            "template_usable_without_private": True,
        }
    if report.get("ok"):
        return {
            "status": "available", "read_only": True, "path": str(target),
            "package_version": report.get("package_version"),
            "available_module_ids": list(report.get("available_module_ids") or []),
            "revoked_module_ids": list(report.get("revoked_module_ids") or []),
            "errors": [],
            "template_usable_without_private": True,
        }
    codes = sorted({str(e.get("code")) for e in (report.get("errors") or []) if isinstance(e, dict)})
    return {
        "status": "degraded", "read_only": True, "path": str(target),
        "package_version": report.get("package_version"),
        "available_module_ids": list(report.get("available_module_ids") or []),
        "revoked_module_ids": list(report.get("revoked_module_ids") or []),
        "error_codes": codes,
        "template_usable_without_private": True,
    }


def assert_module_usable(private_probe: dict, module_id: str) -> None:
    if module_id in (private_probe.get("revoked_module_ids") or []):
        raise SkillEntryError(
            "module_revoked", f"模块已撤销，拒用: {module_id}", {"module_id": module_id}
        )
    if private_probe.get("status") != "available" or module_id not in (private_probe.get("available_module_ids") or []):
        raise SkillEntryError(
            "module_unavailable", f"模块不在可用目录中: {module_id}",
            {"module_id": module_id, "status": private_probe.get("status")},
        )


def _runtime_commands() -> list[str]:
    """从当前运行时 parser 提取实际支持的 CLI 子命令（S61.3 探测）。

    旧运行时缺少新命令（如 build）时返回其真实子命令列表，不虚构。
    解析失败时返回空列表并由调用方标 unverified。
    """
    try:
        from ..cli import build_parser

        parser = build_parser()
    except Exception:
        return []
    for action in parser._actions:  # noqa: SLF001 - argparse 内部结构
        choices = getattr(action, "choices", None)
        if choices:
            return list(choices)
    return []


def probe_capabilities(private_library: Path | str | None = None) -> dict:
    resources = locate_resources()
    private = probe_private_library(private_library)
    typst = shutil.which("typst")
    tesseract = shutil.which("tesseract")
    missing: list[str] = []
    for name in ("templates", "schemas", "skills"):
        if not resources[name]["available"]:
            missing.append(f"resource:{name}")
    if private["status"] != "available":
        missing.append(f"private_library:{private['status']}")
    if typst is None:
        missing.append("external:typst")
    skill_root_info = resources.get("skill_root") or {}
    if not skill_root_info.get("consistent"):
        missing.append("skill_version_mismatch")
    # S61.3：对比同版漂移——版本相同但命令缺失（如缺 build 或新参数）须
    # 明确列出受影响任务，无关功能保留。探测接口缺失时标 unverified。
    runtime_commands = _runtime_commands()
    commands_verified = bool(runtime_commands)
    missing_commands = [c for c in ("build", "review", "export") if commands_verified and c not in runtime_commands]
    if missing_commands:
        missing.append("runtime_missing_commands:" + ",".join(missing_commands))
    return {
        "format": FORMAT_NAME,
        "runtime_version": skill_root_info.get("runtime_version"),
        "skill_version": skill_root_info.get("skill_version"),
        "versions_consistent": bool(skill_root_info.get("consistent")),
        "runtime_commands": runtime_commands,
        "commands_verified": commands_verified,
        "missing_commands": missing_commands,
        "resources": resources,
        "private_library": private,
        "external": {
            "typst": {"available": typst is not None, "path": typst},
            "tesseract_installed": tesseract is not None,
        },
        # 低负载默认：无 OCR、无 GPU、无本地模型、无外部上传、无静默下载。
        "low_load": {
            "ocr_enabled": False,
            "gpu_required": False,
            "local_model_loaded": False,
            "external_upload": False,
            "silent_download": False,
            "network_required": False,
        },
        "missing_resources": missing,
        "template_usable_without_private": bool(resources["templates"]["available"]),
        "default_mode": "local_draft",
        "formal_ready": False,
    }


def mark_demo_entry(request: dict) -> dict:
    out = dict(request)
    out["entry_kind"] = "demo"
    out["explicit_demo"] = True
    out["synthetic"] = True
    return out


def _is_reverse_constructed(req: dict) -> bool:
    if req.get("reverse_constructed") is True:
        return True
    origin = str(req.get("origin") or req.get("source_kind") or req.get("generated_from") or "")
    return origin in _REVERSE_ORIGINS


def guard_entry(request: dict) -> dict:
    """演示入口显式标记；真实入口拒绝演示数据与反向构造要求。"""
    entry_kind = str(request.get("entry_kind") or ("demo" if request.get("demo") else "real"))
    requirements = request.get("requirements") or []
    if entry_kind == "demo":
        if request.get("explicit_demo") is not True:
            raise SkillEntryError(
                "demo_not_marked",
                "演示入口必须显式标记 explicit_demo=True，拒绝冒充真实入口",
            )
        flagged = [r for r in requirements if isinstance(r, dict) and _is_reverse_constructed(r)]
        return {
            "entry_kind": "demo", "explicit_demo": True, "synthetic": True,
            "formal_ready": False,
            "reverse_constructed_count": len(flagged),
        }
    if request.get("demo") or request.get("synthetic") or request.get("explicit_demo"):
        raise SkillEntryError(
            "real_entry_cannot_use_demo",
            "真实入口拒绝演示/合成数据，请改走显式演示入口",
        )
    flagged = [r for r in requirements if isinstance(r, dict) and _is_reverse_constructed(r)]
    if flagged:
        raise SkillEntryError(
            "forbidden_reverse_construction",
            "真实入口拒绝从候选模块反向构造招标要求",
            {"count": len(flagged)},
        )
    if request.get("requirements_origin") in _REVERSE_ORIGINS or request.get("reverse_constructed") is True:
        raise SkillEntryError(
            "forbidden_reverse_construction",
            "真实入口拒绝从候选模块反向构造招标要求",
        )
    return {"entry_kind": "real", "explicit_demo": False, "synthetic": False, "formal_ready": False}


def find_private_leaks(texts: list[str], private_paths: list[str] | None = None) -> list[dict]:
    """公开文本隔离扫描：绝对私有路径、私有批注标记。图片文字需人工/OCR另审，本函数只扫文本层。"""
    leaks: list[dict] = []
    needles = [str(p) for p in (private_paths or []) if p]
    for idx, text in enumerate(texts):
        body = str(text or "")
        for needle in needles:
            if needle and needle in body:
                leaks.append({"index": idx, "code": "private_path_leak", "detail": needle[:80]})
        for hit in sorted({m.group(0)[:40] for m in _ABS_PATH_RE.finditer(body)}):
            leaks.append({"index": idx, "code": "abs_path_leak", "detail": hit})
        for marker in _PRIVATE_MARKERS:
            if marker in body:
                leaks.append({"index": idx, "code": "private_marker_leak", "detail": marker})
    return leaks
