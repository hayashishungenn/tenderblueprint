"""历史资料来源登记表（S22b 结构提取第一步）。

职责边界（ADR-0044）：
- 只登记元数据与内容哈希，不读取正文语义，不改写源文件；
- 输入按不可信数据处理：只读打开、不执行宏/嵌入代码/外部链接；
- 不支持格式不静默跳过：登记为 ``unsupported`` / ``needs_conversion``
  并附 ``next_step``，供后续批次列缺口；
- 与 ``reflib/indexer.py`` 的文件级索引并行存在、互不替代：
  reflib 做整个授权根的增量扫描与脱敏检索，本模块只做
  「待结构提取的历史文件」逐件登记与路径安全校验。

路径安全：
- 路径必须是绝对路径，相对路径直接拒绝；
- 给定授权根 ``root`` 时，解析后（跟随符号链接/junction）必须位于
  根内，逃逸拒绝（``unsafe_path``）；
- 未给 ``root`` 时，文件本身为符号链接直接拒绝（无法校验目标）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from ..ingest.indexer import sha256_file

EXTRACTOR_VERSION = "1.0.0"

SUPPORTED_FORMATS: tuple[str, ...] = ("pdf", "docx", "pptx", "xlsx")
LEGACY_FORMATS = frozenset({"doc", "ppt", "xls"})
ARCHIVE_FORMATS = frozenset({"zip", "7z", "rar", "tar", "gz", "bz2", "xz"})
IMAGE_FORMATS = frozenset(
    {"png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp", "gif"}
)

STATUS_REGISTERED = "registered"
STATUS_UNSUPPORTED = "unsupported"
STATUS_NEEDS_CONVERSION = "needs_conversion"

# Source schema（schemas/source.schema.json）的 type 枚举，复用其字段名。
_SOURCE_TYPES = frozenset(
    {"pdf", "docx", "pptx", "xlsx", "csv", "txt", "markdown", "image", "dxf", "ifc", "other"}
)


class DistillError(RuntimeError):
    """蒸馏结构提取错误，``code`` 为稳定机器码（如 ``unsafe_path``）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def source_id_for_sha256(sha256: str) -> str:
    """由内容哈希派生稳定来源 ID（同内容同 ID，与文件名无关）。"""
    return f"dst-{sha256[:12]}"


def classify_format(path: Path) -> tuple[str, str, str | None]:
    """按扩展名分类，返回 (format, status, next_step)。

    支持格式直接 ``registered``；旧 Office 登记 ``needs_conversion``；
    压缩包、图片与其他格式登记 ``unsupported`` 并给下一步说明。
    """
    ext = path.suffix.lower().lstrip(".") or "other"
    if ext in SUPPORTED_FORMATS:
        return ext, STATUS_REGISTERED, None
    if ext in LEGACY_FORMATS:
        return (
            ext,
            STATUS_NEEDS_CONVERSION,
            "旧格式需在隔离副本中转换为 DOCX/PPTX/XLSX 或导出 PDF 后重新登记；"
            "本批不执行转换，也不读 OLE 复合文档内容",
        )
    if ext in ARCHIVE_FORMATS:
        return (
            ext,
            STATUS_UNSUPPORTED,
            "压缩包需先解压并逐成员登记；本批只登记压缩包本身，不解压原件",
        )
    if ext in IMAGE_FORMATS:
        return (
            ext,
            STATUS_UNSUPPORTED,
            "图片无可提取文本层；OCR 不在本批范围，需文本时另行 OCR 后登记",
        )
    return (
        ext,
        STATUS_UNSUPPORTED,
        "格式不在 S22b 支持域（PDF/DOCX/PPTX/XLSX）；请提供可读的导出件后重新登记",
    )


def _checked_resolved(path: Path, root: Path | None) -> Path:
    """校验绝对路径与根包含关系，返回解析后路径；违规抛 DistillError。"""
    raw = Path(path).expanduser()
    if not raw.is_absolute():
        raise DistillError(
            "relative_path_refused",
            f"来源路径必须是绝对路径，相对路径拒绝登记: {raw}",
            {"path": str(raw)},
        )
    if root is not None:
        root_resolved = Path(root).expanduser().resolve()
        resolved = raw.resolve()
        try:
            resolved.relative_to(root_resolved)
        except ValueError:
            raise DistillError(
                "unsafe_path",
                "来源路径解析后越出授权根（符号链接/junction 逃逸），拒绝登记；"
                "请把文件放回授权根内或改用根内真实路径",
                {"path": str(raw), "resolved": str(resolved)},
            ) from None
        return resolved
    if raw.is_symlink():
        raise DistillError(
            "unsafe_path",
            f"来源文件本身是符号链接且未提供授权根校验逃逸目标，拒绝登记: {raw}；"
            "请提供 root 参数或改用真实路径",
            {"path": str(raw)},
        )
    return raw.resolve()


def register_source(path: Path | str, root: Path | str | None = None) -> dict:
    """登记单个历史文件并返回 JSON 安全的来源记录。

    只读取文件字节计算 SHA-256 并 stat，不修改源文件。
    不支持格式照常登记（状态为 unsupported/needs_conversion），
    不静默跳过；文件不存在或非普通文件时抛 ``source_missing``。
    """
    resolved = _checked_resolved(Path(path), Path(root) if root is not None else None)
    if not resolved.is_file():
        raise DistillError(
            "source_missing",
            f"来源文件不存在或不是普通文件: {resolved}",
            {"path": str(resolved)},
        )
    fmt, status, next_step = classify_format(resolved)
    stat = resolved.stat()
    digest = sha256_file(resolved)
    record = {
        "source_id": source_id_for_sha256(digest),
        "path": str(resolved),
        "format": fmt,
        "type": fmt if fmt in _SOURCE_TYPES else "other",
        "sha256": digest,
        "size": stat.st_size,
        "size_bytes": stat.st_size,
        "mtime": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
        "mtime_ns": stat.st_mtime_ns,
        "status": status,
        "extractor_version": EXTRACTOR_VERSION,
        "next_step": next_step,
        "notes": "",
    }
    return record


def register_sources(
    paths: list[Path | str], root: Path | str | None = None
) -> list[dict]:
    """批量登记并按路径排序返回（任一路径违规整批抛错，不部分成功）。"""
    records = [register_source(p, root=root) for p in paths]
    records.sort(key=lambda r: r["path"])
    return records


def unsupported_sources(records: list[dict]) -> list[dict]:
    """从来源表中筛出未进入结构提取的文件（unsupported/needs_conversion）。"""
    return [
        r
        for r in records
        if r.get("status") in (STATUS_UNSUPPORTED, STATUS_NEEDS_CONVERSION)
    ]


__all__ = [
    "ARCHIVE_FORMATS",
    "EXTRACTOR_VERSION",
    "IMAGE_FORMATS",
    "LEGACY_FORMATS",
    "STATUS_NEEDS_CONVERSION",
    "STATUS_REGISTERED",
    "STATUS_UNSUPPORTED",
    "SUPPORTED_FORMATS",
    "DistillError",
    "classify_format",
    "register_source",
    "register_sources",
    "source_id_for_sha256",
    "unsupported_sources",
]
