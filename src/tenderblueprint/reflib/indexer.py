"""本地参考库只读扫描、增量索引、检索与公开脱敏投影。

安全边界：
- 原文件只读：本模块从不写、改名、删除授权根内任何文件；只写私有索引目录。
- 链接逃逸：符号链接文件解析后不在授权根内时登记 ``symlink_escape`` 且不读取内容；
  符号链接目录不跟随（防循环与越界）。
- 不可信文档内容：只读字节、ZIP 目录、PDF 结构与页数元数据定位信息；不执行宏/脚本/
  嵌入对象，不把文档文字当指令。分类推断仅来自路径关键词与结构探针，标 hint。
- 隐私：索引文件只存私有目录；``public_list_item``/``public_summary`` 永不含相对路径、
  绝对路径与文件名。真实文件名只在本机 Agent 显式 ``show``/按样本精读时使用，
  不进日志、报告与公开仓库。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from ..ingest.indexer import IMAGE_SUFFIXES, detect_type as ingest_detect_type, sha256_file
from ..workflow.state import is_link_or_junction
from .config import (
    LibraryConfig,
    ReferenceRoot,
    ReflibError,
    load_config,
    resolve_index_dir,
)

INDEX_FILE_NAME = "index.json"
INDEX_VERSION = 1

SKIP_DIR_NAMES = {".git", ".svn", "__pycache__", "node_modules", ".mypy_cache", ".pytest_cache"}
OLE_HEAD = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

IMAGE_MAGICS: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "PNG"),
    (b"\xff\xd8\xff", "JPEG"),
    (b"GIF87a", "GIF"),
    (b"GIF89a", "GIF"),
    (b"BM", "BMP"),
    (b"RIFF", "WEBP"),
    (b"II*\x00", "TIFF"),
    (b"MM\x00*", "TIFF"),
)

# 路径关键词 → 分类提示（仅文件名/目录名启发，绝不凭文件名认定已投标/中标）
CATEGORY_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("施工组织设计", "施工组织设计"),
    ("专项方案", "专项方案"),
    ("施工方案", "施工方案"),
    ("技术标", "技术标"),
    ("图册", "图册"),
    ("招标文件", "招标文件"),
    ("招标", "招标文件"),
    ("图纸", "图纸"),
    ("工程量清单", "清单"),
    ("清单", "清单"),
    ("简历", "人员资料"),
    ("人员", "人员资料"),
    ("图集", "标准图集"),
    ("规范", "标准规范"),
    ("标准", "标准规范"),
)
DISCIPLINE_KEYWORDS: tuple[str, ...] = (
    "暖通", "空调", "机电", "给排水", "消防", "电气", "房建", "建筑",
    "装修", "装饰", "市政", "钢结构", "弱电", "智能化", "通风",
)
CHAPTER_KEYWORDS: tuple[str, ...] = (
    "概况", "部署", "进度", "质量", "安全", "环保", "文明施工", "验收",
    "劳动力", "平面布置", "机械设备", "材料", "组织机构", "资源计划",
)
_VERSION_WORDS_RE = re.compile(
    r"(草稿|初稿|修改稿|定稿|最终版|最终稿|终稿|正式版|投标版|副本|备份|copy)",
    re.IGNORECASE,
)
_VERSION_SUFFIX_RE = re.compile(r"[-_\s]*[vV]?\d+(?:\.\d+)*$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sample_id_for(root_id: str, rel_posix: str) -> str:
    digest = hashlib.sha256(f"{root_id}:{rel_posix}".encode("utf-8")).hexdigest()[:12]
    return f"ref-{digest}"


def is_placeholder_name(name: str) -> bool:
    """百度网盘等云占位文件名识别（后缀链中含 baiduyun 即占位）。"""
    parts = name.lower().split(".")
    return "baiduyun" in parts


def _is_offline_placeholder(path: Path) -> bool:
    """Windows 云文件离线属性（FILE_ATTRIBUTE_OFFLINE=0x1000）只读探测。"""
    try:
        attrs = getattr(os.stat(path), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & 0x1000)


def _is_lock_temp(name: str) -> bool:
    low = name.lower()
    return (
        name.startswith("~$")
        or low.endswith((".tmp", ".temp", ".part", ".crdownload", ".download"))
    )


def _extension(path: Path) -> str:
    return path.suffix.lower().lstrip(".")


def _type_for(path: Path, allowed: set[str]) -> str:
    ext = _extension(path)
    if ext == "zip":
        return "zip"
    if ext in ("doc", "ppt", "xls"):
        return "legacy_office"
    detected = ingest_detect_type(path)
    if detected == "other" and ext in IMAGE_SUFFIXES:
        return "image"
    if detected in ("txt", "markdown", "csv"):
        return "text"
    return detected


def _hints(rel_posix: str, file_name: str) -> dict:
    text = rel_posix
    low = text.lower()
    category = "未分类"
    for kw, label in CATEGORY_KEYWORDS:
        if kw in text:
            category = label
            break
    discipline = "未识别"
    for kw in DISCIPLINE_KEYWORDS:
        if kw in text:
            discipline = kw
            break
    chapters = [kw for kw in CHAPTER_KEYWORDS if kw in text]
    if "暗标" in text:
        bid_mode = "暗标"
    elif "明标" in text:
        bid_mode = "明标"
    else:
        bid_mode = "unknown"
    if any(w in text for w in ("草稿", "初稿", "修改稿")) or "draft" in low:
        version_hint = "draft"
    elif any(w in text for w in ("定稿", "最终", "终稿", "正式版", "投标版")):
        # 无论文件名如何写，都只算候选，不认定已提交或中标。
        version_hint = "final_candidate"
    else:
        version_hint = "unknown"
    return {
        "category_hint": category,
        "discipline": discipline,
        "chapter_hints": chapters,
        "bid_mode_hint": bid_mode,
        "version_hint": version_hint,
        "is_draft_hint": version_hint == "draft",
        "classification_source": "filename_heuristic",
        "_file_name": file_name,
    }


def _normalized_stem(file_name: str) -> str:
    stem = Path(file_name).stem
    stem = _VERSION_WORDS_RE.sub("", stem)
    stem = _VERSION_SUFFIX_RE.sub("", stem)
    stem = re.sub(r"\d{4,}.*$", "", stem)
    return re.sub(r"[\s\-_()（）\[\]【】]+", "", stem).lower()


# ---------------- 轻量结构探针（只读结构，不抽全文） ----------------

def _probe_pdf(path: Path) -> tuple[str, str, dict]:
    import logging

    try:
        from pypdf import PdfReader
    except ImportError:
        return "parser_missing", "未安装 pypdf，无法核实 PDF 结构", {}
    # pypdf 默认向 stderr 打印解析噪声（含字节片段），探针期间静默其日志
    pypdf_logger = logging.getLogger("pypdf")
    old_disabled = pypdf_logger.disabled
    pypdf_logger.disabled = True
    try:
        return _probe_pdf_inner(path, PdfReader)
    finally:
        pypdf_logger.disabled = old_disabled


def _probe_pdf_inner(path: Path, PdfReader) -> tuple[str, str, dict]:  # noqa: N803 - 与 pypdf 类同名
    try:
        reader = PdfReader(str(path))
    except Exception as exc:  # noqa: BLE001 - 只登记类型，不回显内容
        return "corrupt", f"PDF 打开失败（{type(exc).__name__}）", {}
    if reader.is_encrypted:
        return "encrypted", "PDF 已加密，未尝试解密", {}
    try:
        page_count = len(reader.pages)
    except Exception as exc:  # noqa: BLE001
        return "corrupt", f"PDF 页数读取失败（{type(exc).__name__}）", {}
    extra: dict = {"page_count": page_count}
    try:
        if reader.pages:
            mb = reader.pages[0].mediabox
            w, h = float(mb.width), float(mb.height)
            extra["page_size_class"] = _page_size_class(w, h)
    except Exception:  # noqa: BLE001 - 尺寸仅提示，失败不影响可读状态
        pass
    try:
        outline = reader.outline
        titles = [_outline_title(item) for item in outline][:80]
        titles = [t for t in titles if t]
        if titles:
            extra["outline_titles"] = titles
    except Exception:  # noqa: BLE001
        pass
    return "readable", "", extra


def _outline_title(item: object) -> str | None:
    title = getattr(item, "title", None)
    return str(title).strip()[:80] if isinstance(title, str) and title.strip() else None


def _page_size_class(w: float, h: float) -> str:
    def close(a: float, b: float) -> bool:
        return abs(a - b) <= 4.0

    if close(w, 595.3) and close(h, 841.9):
        return "A4纵向"
    if close(w, 841.9) and close(h, 595.3):
        return "A4横向"
    if w > 0 and h > 0 and abs(w / h - 16 / 9) < 0.05:
        return "16:9"
    if w > 0 and h > 0 and abs(w / h - 4 / 3) < 0.05:
        return "4:3"
    return "other"


def _read_head(path: Path, n: int) -> bytes:
    """仅读文件头 N 字节（R2.3.12：避免大文件全量读入 OOM）。"""
    try:
        with path.open("rb") as fh:
            return fh.read(n)
    except OSError:
        return b""


def _probe_office(path: Path, file_type: str) -> tuple[str, str, dict]:
    head = _read_head(path, 8)
    if head.startswith(OLE_HEAD):
        return (
            "encrypted",
            "文件为 OLE 复合文档头（加密 Office 或旧格式 DOC/PPT/XLS），未解析内容",
            {},
        )
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            bad = zf.testzip()
    except Exception as exc:  # noqa: BLE001
        return "corrupt", f"Office ZIP 结构损坏（{type(exc).__name__}）", {}
    if bad is not None:
        return "corrupt", "Office ZIP 内成员 CRC 校验失败", {}
    extra: dict = {}
    if file_type == "pptx":
        extra["slide_count"] = sum(
            1 for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)
        )
        extra["has_media"] = any(n.startswith("ppt/media/") for n in names)
    elif file_type == "xlsx":
        extra["sheet_count"] = sum(
            1 for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n)
        )
    elif file_type == "docx":
        extra["paragraph_count"] = _docx_paragraph_count(path)
    return "readable", "", extra


def _docx_paragraph_count(path: Path) -> int | None:
    try:
        import docx

        document = docx.Document(str(path))
        return len(document.paragraphs)
    except Exception:  # noqa: BLE001 - 结构提示失败不判损坏
        return None


def _probe_zip(path: Path) -> tuple[str, str, dict]:
    try:
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
    except Exception as exc:  # noqa: BLE001
        return "corrupt", f"ZIP 打开失败（{type(exc).__name__}）", {}
    inner = Counter(Path(n).suffix.lower().lstrip(".") or "(none)" for n in names)
    return "readable", "仅登记压缩包成员名录计数，未解压原件", {
        "member_count": len(names),
        "inner_ext_counts": dict(inner.most_common(12)),
    }


def _probe_image(path: Path) -> tuple[str, str, dict]:
    head = _read_head(path, 16)
    for magic, _label in IMAGE_MAGICS:
        if head.startswith(magic):
            extra: dict = {}
            try:
                from PIL import Image

                with Image.open(path) as img:
                    extra["image_size"] = {"width": img.width, "height": img.height}
            except Exception:  # noqa: BLE001 - 尺寸可选
                pass
            return "readable", "", extra
    return "corrupt", "图片魔数与扩展名不符", {}


def _probe_dxf(path: Path) -> tuple[str, str, dict]:
    head = _read_head(path, 65536)
    try:
        text_head = head.decode("utf-8", errors="ignore").upper()
    except Exception:  # noqa: BLE001
        text_head = ""
    if "SECTION" not in text_head and "ENTITIES" not in text_head:
        return "corrupt", "DXF 头部未见 SECTION/ENTITIES 标记", {}
    extra: dict = {"measurement_allowed": False}
    try:
        import ezdxf

        doc = ezdxf.readfile(str(path))
        extra["entity_count"] = len(list(doc.modelspace()))
    except Exception:  # noqa: BLE001 - 探针失败不否定文本结构
        extra["entity_count_note"] = "ezdxf 实体计数失败，仅文本结构探针"
    return "readable", "", extra


def _probe_text(path: Path) -> tuple[str, str, dict]:
    raw = _read_head(path, 8192)
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            raw.decode(enc)
            return "readable", "", {"encoding_hint": enc}
        except UnicodeDecodeError:
            continue
    return "readable", "文本有解码异常字节，按替换解码提示（需人工复核）", {}


def _probe(path: Path, file_type: str) -> tuple[str, str, dict]:
    if file_type == "pdf":
        return _probe_pdf(path)
    if file_type in ("docx", "pptx", "xlsx"):
        return _probe_office(path, file_type)
    if file_type == "zip":
        return _probe_zip(path)
    if file_type == "image":
        return _probe_image(path)
    if file_type == "dxf":
        return _probe_dxf(path)
    if file_type == "text":
        return _probe_text(path)
    return "unsupported_format", f"不支持的结构探针: {file_type}", {}


# ---------------- 扫描 ----------------

def _iter_root_files(root: ReferenceRoot, summary: dict) -> list[tuple[Path, str, str]]:
    """只读遍历授权根，返回 (路径, 相对POSIX路径, 特殊状态)。

    特殊状态：symlink_escape（链接指向根外，不读内容）、skip_dir。
    符号链接目录不跟随；SKIP_DIR_NAMES 跳过并计数。
    """
    root_path = Path(root.path).expanduser()
    try:
        root_resolved = root_path.resolve()
    except OSError:
        return []
    found: list[tuple[Path, str, str]] = []
    for dirpath, dirnames, filenames in os.walk(root_path, followlinks=False):
        # 目录剪枝：跳过 VCS/缓存 + 符号链接/junction 目录（R2.3.11：
        # Junction 的 is_symlink() 为 False，须用 is_link_or_junction，
        # 并校验 resolve() 不越出授权根）。
        kept: list[str] = []
        for d in dirnames:
            full = Path(dirpath) / d
            if d in SKIP_DIR_NAMES:
                summary["skipped_dirs"] += 1
                continue
            if is_link_or_junction(full):
                summary["symlink_dirs_skipped"] += 1
                continue
            try:
                full.resolve().relative_to(root_resolved)
            except (ValueError, OSError):
                summary["symlink_dirs_skipped"] += 1
                continue
            kept.append(d)
        dirnames[:] = kept
        for name in filenames:
            p = Path(dirpath) / name
            try:
                rel = p.relative_to(root_path).as_posix()
            except ValueError:
                summary["outside_root_files"] += 1
                continue
            try:
                resolved = p.resolve()
                resolved.relative_to(root_resolved)
                special = ""
            except (ValueError, OSError):
                special = "symlink_escape"
            found.append((p, rel, special))
    return found


def _assign_duplicate_groups(entries: list[dict]) -> None:
    by_hash: dict[str, list[dict]] = {}
    by_stem: dict[str, list[dict]] = {}
    for e in entries:
        if e.get("sha256"):
            by_hash.setdefault(e["sha256"], []).append(e)
        stem = _normalized_stem(e.get("file_name", ""))
        if stem:
            by_stem.setdefault(stem, []).append(e)
    stem_groups = {}
    for stem, group in by_stem.items():
        # 同名归一化但哈希不同 = 近重复版本；全同哈希归入精确重复
        hashes = {g.get("sha256") for g in group if g.get("sha256")}
        if len(group) > 1 and len(hashes) > 1:
            gid = "near-" + hashlib.sha256(stem.encode("utf-8")).hexdigest()[:10]
            stem_groups[gid] = group
    for e in entries:
        sha = e.get("sha256")
        if sha and len(by_hash.get(sha, [])) > 1:
            e["exact_duplicate_group"] = "exact-" + sha[:10]
            e["duplicate_kind"] = "exact_hash"
        else:
            e["exact_duplicate_group"] = None
            e["duplicate_kind"] = ""
        stem = _normalized_stem(e.get("file_name", ""))
        near = None
        for gid, group in stem_groups.items():
            if e in group:
                near = gid
                break
        e["near_duplicate_group"] = near
        if near and not e["duplicate_kind"]:
            e["duplicate_kind"] = "near_name_version"
        e.pop("_file_name", None)


def _scan_root(
    root: ReferenceRoot,
    prev_by_key: dict[tuple[str, str], dict],
    full: bool,
) -> tuple[list[dict], dict, dict]:
    root_path = Path(root.path).expanduser()
    summary = {
        "skipped_dirs": 0,
        "symlink_dirs_skipped": 0,
        "outside_root_files": 0,
        "files_seen": 0,
    }
    root_info: dict = {
        "root_id": root.id,
        "purpose": root.purpose,
        "sensitivity": root.sensitivity,
        "status": "ok",
    }
    if not root_path.is_dir():
        root_info["status"] = "reference_root_unavailable"
        root_info["detail"] = "授权根不存在或不可达（路径见私有配置）"
        return [], summary, root_info

    allowed = {f.lower().lstrip(".") for f in root.allowed_formats}
    entries: list[dict] = []
    scanned_at = _utc_now()
    for path, rel, special in _iter_root_files(root, summary):
        summary["files_seen"] += 1
        sid = sample_id_for(root.id, rel)
        hints = _hints(rel, path.name)
        file_name = hints.pop("_file_name")
        ext = _extension(path)
        entry: dict = {
            "sample_id": sid,
            "root_id": root.id,
            "rel_path": rel,
            "path_abs": str(path),
            "file_name": file_name,
            "ext": ext,
            "sensitivity": root.sensitivity,
            "purpose": root.purpose,
            "scanned_at": scanned_at,
            **hints,
        }
        # 特殊状态优先：占位/临时/逃逸不读内容、不哈希
        if special == "symlink_escape":
            entry.update(file_type="other", readable_status="symlink_escape",
                         status_detail="链接解析后越出授权根，未读取内容",
                         sha256=None, size_bytes=None, mtime=None, mtime_ns=None)
            entries.append(entry)
            continue
        if path.name.startswith(".") and not _extension(path):
            summary.setdefault("hidden_skipped", 0)
            summary["hidden_skipped"] += 1
            continue
        if _is_lock_temp(path.name):
            entry.update(file_type="other", readable_status="lock_temp",
                         status_detail="锁文件/临时文件，未读取内容",
                         sha256=None, size_bytes=None, mtime=None, mtime_ns=None)
            entries.append(entry)
            continue
        if is_placeholder_name(path.name) or _is_offline_placeholder(path):
            # 去掉 .baiduyun 占位后缀链取底层扩展名，仅作类型提示
            parts = [p for p in path.name.lower().split(".") if p != "baiduyun"]
            underlying = parts[-1] if len(parts) > 1 else ""
            entry.update(file_type=underlying or "other",
                         readable_status="placeholder",
                         status_detail="云同步占位文件，未触发下载、未读取内容",
                         sha256=None, size_bytes=None, mtime=None, mtime_ns=None)
            entries.append(entry)
            continue
        try:
            st = path.stat()
        except OSError as exc:
            entry.update(file_type="other", readable_status="permission_error",
                         status_detail=f"无法 stat（{type(exc).__name__}）",
                         sha256=None, size_bytes=None, mtime=None, mtime_ns=None)
            entries.append(entry)
            continue
        entry["size_bytes"] = st.st_size
        entry["mtime_ns"] = st.st_mtime_ns
        entry["mtime"] = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()
        if ext not in allowed:
            entry.update(file_type=_extension(path) or "other",
                         readable_status="format_not_allowed",
                         status_detail=f"扩展名 {ext or '(无)'} 不在该根允许格式内，仅登记元数据",
                         sha256=None)
            entries.append(entry)
            continue
        if st.st_size == 0:
            entry.update(file_type=ext or "other", readable_status="empty",
                         status_detail="零字节文件", sha256=None)
            entries.append(entry)
            continue
        file_type = _type_for(path, allowed)
        entry["file_type"] = file_type
        # 增量：大小+mtime 未变且有旧哈希时复用哈希与探针结果
        prev = prev_by_key.get((root.id, rel))
        if (
            not full and prev is not None
            and prev.get("size_bytes") == st.st_size
            and prev.get("mtime_ns") == st.st_mtime_ns
            and prev.get("sha256")
        ):
            for key in ("sha256", "readable_status", "status_detail", "page_count",
                        "slide_count", "sheet_count", "paragraph_count", "outline_titles",
                        "page_size_class", "member_count", "inner_ext_counts",
                        "image_size", "entity_count", "has_media"):
                if prev.get(key) is not None:
                    entry[key] = prev[key]
            entry.setdefault("readable_status", "readable")
            entry["_change"] = "unchanged"
            entries.append(entry)
            continue
        try:
            entry["sha256"] = sha256_file(path)
        except OSError as exc:
            entry.update(readable_status="permission_error",
                         status_detail=f"读取失败（{type(exc).__name__}）", sha256=None)
            entries.append(entry)
            continue
        if file_type == "legacy_office":
            entry.update(
                readable_status="unsupported_format",
                status_detail="旧格式 DOC/PPT/XLS 需转换后才能解析（可用 PDF/DOCX 导出件替代）",
            )
            entry["_change"] = "updated" if prev is not None else "added"
            entries.append(entry)
            continue
        try:
            status, detail, extra = _probe(path, file_type)
        except OSError as exc:
            status, detail, extra = "permission_error", f"探针读取失败（{type(exc).__name__}）", {}
        entry["readable_status"] = status
        entry["status_detail"] = detail
        entry.update(extra)
        entry["_change"] = "updated" if prev is not None else "added"
        entries.append(entry)

    _assign_duplicate_groups(entries)
    root_info["file_count"] = len(entries)
    return entries, summary, root_info


def load_index(index_path: Path | str) -> dict:
    p = Path(index_path)
    if not p.is_file():
        raise ReflibError(
            "index_missing",
            f"参考库索引不存在: {p}；请先运行 reflib scan 生成私有索引",
        )
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise ReflibError("index_invalid", f"参考库索引不可读: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != INDEX_VERSION:
        raise ReflibError("index_invalid", "参考库索引版本不受支持，请重新 scan")
    return data


def index_path_for(cfg: LibraryConfig, config_path: Path | None = None) -> Path:
    return resolve_index_dir(cfg, config_path) / INDEX_FILE_NAME


def scan_library(
    cfg: LibraryConfig | None = None,
    config_path: Path | str | None = None,
    full: bool = False,
) -> dict:
    """只读扫描全部启用根并写私有增量索引，返回公开脱敏摘要（不含真实路径）。

    ``full=True`` 强制全量重哈希；否则按 size+mtime_ns 复用旧哈希。
    全部启用根不可用时抛 reference_root_unavailable。
    """
    if cfg is None:
        cfg, resolved_cfg = load_config(config_path)
    else:
        resolved_cfg = Path(config_path).resolve() if config_path else None
    idx_path = index_path_for(cfg, resolved_cfg)
    prev_entries: list[dict] = []
    if idx_path.is_file() and not full:
        try:
            prev_entries = load_index(idx_path).get("entries", [])
        except ReflibError:
            prev_entries = []
    prev_by_key = {
        (e.get("root_id", ""), e.get("rel_path", "")): e for e in prev_entries if e.get("rel_path")
    }

    enabled = cfg.enabled_roots()
    if not enabled:
        raise ReflibError("reference_root_unavailable", "配置中没有启用的参考根")

    all_entries: list[dict] = []
    root_infos: list[dict] = []
    skipped_total = Counter()
    unavailable = 0
    for root in enabled:
        entries, summary, info = _scan_root(root, prev_by_key, full=full)
        if info["status"] != "ok":
            unavailable += 1
            root_infos.append({k: v for k, v in info.items() if k != "path_abs"})
            continue
        for k, v in summary.items():
            if isinstance(v, int):
                skipped_total[k] += v
        all_entries.extend(entries)
        root_infos.append(info)
    if unavailable == len(enabled):
        raise ReflibError(
            "reference_root_unavailable",
            "全部参考根不可用（不存在或不可达）；请核对私有配置中的授权根路径",
        )

    def _change_of(e: dict) -> str:
        marked = e.pop("_change", None)
        if marked:
            return marked
        return "unchanged" if (e["root_id"], e["rel_path"]) in prev_by_key else "added"

    changes = Counter(_change_of(e) for e in all_entries)
    seen_keys = {(e["root_id"], e["rel_path"]) for e in all_entries}
    removed = [
        {
            "sample_id": e.get("sample_id"),
            "root_id": e.get("root_id"),
            "rel_path": e.get("rel_path"),
        }
        for (rid, rel), e in prev_by_key.items()
        if (rid, rel) not in seen_keys
    ] if not full else []

    by_type = Counter(e.get("file_type", "other") for e in all_entries)
    by_status = Counter(e.get("readable_status", "") for e in all_entries)
    index_data = {
        "version": INDEX_VERSION,
        "generated_at": _utc_now(),
        "note": "本机私有索引：含真实相对路径，仅存放在私有目录，禁止提交 Git 或上传外部服务。",
        "roots": root_infos,
        "totals": {
            "files": len(all_entries),
            "by_type": dict(by_type.most_common()),
            "by_readable_status": dict(by_status.most_common()),
            "added": changes.get("added", 0),
            "updated": changes.get("updated", 0),
            "unchanged": changes.get("unchanged", 0),
            "removed": len(removed),
        },
        "skipped": dict(skipped_total),
        "removed": removed,
        "entries": sorted(all_entries, key=lambda e: (e.get("root_id", ""), e.get("rel_path", ""))),
    }
    idx_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = idx_path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(index_data, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8", newline="\n",
    )
    tmp.replace(idx_path)
    return public_summary(index_data)


def public_summary(index: dict) -> dict:
    """公开摘要：只含聚合数字与根 id，不含任何真实路径/文件名。"""
    roots = []
    for r in index.get("roots", []):
        roots.append({
            "root_id": r.get("root_id"),
            "purpose": r.get("purpose"),
            "sensitivity": r.get("sensitivity"),
            "status": r.get("status"),
            "file_count": r.get("file_count"),
        })
    return {
        "version": index.get("version"),
        "generated_at": index.get("generated_at"),
        "roots": roots,
        "totals": index.get("totals", {}),
        "skipped": index.get("skipped", {}),
        "removed_count": len(index.get("removed", [])),
    }


def public_list_item(entry: dict) -> dict:
    """脱敏列表项：永不含 rel_path/path_abs/file_name。"""
    return {
        "sample_id": entry.get("sample_id"),
        "root_id": entry.get("root_id"),
        "ext": entry.get("ext"),
        "file_type": entry.get("file_type"),
        "readable_status": entry.get("readable_status"),
        "size_bytes": entry.get("size_bytes"),
        "page_count": entry.get("page_count"),
        "slide_count": entry.get("slide_count"),
        "sheet_count": entry.get("sheet_count"),
        "category_hint": entry.get("category_hint"),
        "discipline": entry.get("discipline"),
        "bid_mode_hint": entry.get("bid_mode_hint"),
        "version_hint": entry.get("version_hint"),
        "is_draft_hint": entry.get("is_draft_hint"),
        "page_size_class": entry.get("page_size_class"),
        "duplicate_kind": entry.get("duplicate_kind") or "",
        "exact_duplicate_group": entry.get("exact_duplicate_group"),
        "near_duplicate_group": entry.get("near_duplicate_group"),
        "sensitivity": entry.get("sensitivity"),
    }


def list_samples(
    index: dict,
    root_id: str | None = None,
    file_type: str | None = None,
    readable_status: str | None = None,
) -> list[dict]:
    """返回脱敏列表（默认投影不含路径/文件名）。"""
    out = []
    for e in index.get("entries", []):
        if root_id and e.get("root_id") != root_id:
            continue
        if file_type and e.get("file_type") != file_type:
            continue
        if readable_status and e.get("readable_status") != readable_status:
            continue
        out.append(public_list_item(e))
    return out


def get_sample(index: dict, sample_id: str) -> dict:
    """本机显式查询单个样本的完整私有条目（含路径，供本机精读定位）。"""
    for e in index.get("entries", []):
        if e.get("sample_id") == sample_id:
            return dict(e)
    raise ReflibError("sample_not_found", f"未找到样本: {sample_id}；请先 reflib scan 或 reflib list 核对")


def select_samples(
    index: dict,
    query: str | None = None,
    discipline: str | None = None,
    chapter: str | None = None,
    file_type: str | None = None,
    bid_mode: str | None = None,
    category: str | None = None,
    readable_only: bool = True,
    limit: int = 5,
) -> list[dict]:
    """按关键词/专业/章节挑选最相关的可读历史样本（本地匹配，不调用外部模型）。

    返回脱敏命中（sample_id、分数、理由字段名）；理由只报命中的字段类别，
    不回显真实文件名与正文。Agent 选定后用 ``get_sample`` 在本机定位精读。
    """
    terms = [t for t in re.split(r"[\s,，、;；]+", query or "") if t]
    hits: list[dict] = []
    for e in index.get("entries", []):
        if readable_only and e.get("readable_status") != "readable":
            continue
        if discipline and discipline not in (e.get("discipline") or ""):
            continue
        if file_type and e.get("file_type") != file_type:
            continue
        if bid_mode and e.get("bid_mode_hint") != bid_mode:
            continue
        if category and e.get("category_hint") != category:
            continue
        if chapter and chapter not in (e.get("chapter_hints") or []):
            continue
        score = 0
        reasons: list[str] = []
        haystacks = {
            "rel_path": e.get("rel_path") or "",
            "category_hint": e.get("category_hint") or "",
            "discipline": e.get("discipline") or "",
            "chapter_hints": " ".join(e.get("chapter_hints") or []),
            "outline_titles": " ".join(e.get("outline_titles") or []),
        }
        for term in terms:
            matched = [field for field, text in haystacks.items() if term in text]
            if matched:
                score += 3 if "rel_path" in matched else 2
                for f in matched:
                    reasons.append(f"命中:{f}")
        if terms and score == 0:
            continue
        # 无查询词时，仅结构过滤命中者按类型/页数给基础分，保证确定性排序
        if not terms:
            score = 1 if e.get("file_type") in ("pdf", "docx", "pptx") else 0
        hits.append({
            "sample_id": e.get("sample_id"),
            "root_id": e.get("root_id"),
            "file_type": e.get("file_type"),
            "readable_status": e.get("readable_status"),
            "page_count": e.get("page_count"),
            "slide_count": e.get("slide_count"),
            "category_hint": e.get("category_hint"),
            "discipline": e.get("discipline"),
            "bid_mode_hint": e.get("bid_mode_hint"),
            "version_hint": e.get("version_hint"),
            "duplicate_kind": e.get("duplicate_kind") or "",
            "score": score,
            "reasons": sorted(set(reasons)),
        })
    hits.sort(key=lambda h: (-h["score"], h["sample_id"] or ""))
    return hits[: max(limit, 0)]


__all__ = [
    "INDEX_FILE_NAME",
    "INDEX_VERSION",
    "get_sample",
    "index_path_for",
    "is_placeholder_name",
    "list_samples",
    "load_index",
    "public_list_item",
    "public_summary",
    "sample_id_for",
    "scan_library",
    "select_samples",
]
