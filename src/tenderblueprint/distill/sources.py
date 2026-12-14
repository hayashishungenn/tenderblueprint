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
from ..workflow.state import is_link_or_junction

EXTRACTOR_VERSION = "1.0.0"

# S22e P2-6：不可信输入文件大小硬上限（256 MiB）。register_source 在读全文
# 计算哈希前先 stat，超限直接抛 source_too_large，不读全文。
# 测试可 monkeypatch 本常量调小上限验证拒绝路径。
MAX_SOURCE_SIZE_BYTES = 256 * 1024 * 1024
# 兼容别名（与主常量保持同一数值；代码实际读取 MAX_SOURCE_SIZE_BYTES）。
SOURCE_SIZE_LIMIT_BYTES = MAX_SOURCE_SIZE_BYTES
SOURCE_SIZE_LIMIT = MAX_SOURCE_SIZE_BYTES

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
    # R2.3.11：junction 的 is_symlink() 为 False，须一并拒绝。
    if is_link_or_junction(raw):
        raise DistillError(
            "unsafe_path",
            f"来源文件本身是符号链接/junction且未提供授权根校验逃逸目标，拒绝登记: {raw}；"
            "请提供 root 参数或改用真实路径",
            {"path": str(raw)},
        )
    return raw.resolve()


def _source_size_limit() -> int:
    """当前生效的大小上限：任一别名常量被 monkeypatch 调小即生效（取较小者）。"""
    default_limit = 256 * 1024 * 1024
    candidates = [
        globals().get("MAX_SOURCE_SIZE_BYTES", default_limit),
        globals().get("SOURCE_SIZE_LIMIT_BYTES", default_limit),
        globals().get("SOURCE_SIZE_LIMIT", default_limit),
    ]
    changed = [value for value in candidates if value != default_limit]
    return min(changed) if changed else default_limit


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
    # S22e P2-6：哈希前先按 stat 大小拦截（不读全文）；上限常量可 monkeypatch。
    size_limit = _source_size_limit()
    if stat.st_size > size_limit:
        raise DistillError(
            "source_too_large",
            f"来源文件过大（{stat.st_size} 字节，上限 {size_limit} 字节），拒绝登记: {resolved}",
            {"path": str(resolved), "size": stat.st_size, "size_limit": size_limit},
        )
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


def validate_source_record(
    source: dict,
    target: Path | str,
    root: Path | str | None = None,
) -> dict:
    """核对直调提取器传入的 ``source=`` 记录与目标文件一致（S22e P2-7）。

    保留 ``source=`` 参数时必须同时满足：``source["path"]`` 解析后等于目标
    文件、``source["sha256"]`` 等于目标文件实际哈希、且不越出 ``root``
    （给定 root 时经 _checked_resolved 校验）。任一不符抛 ``source_mismatch``，
    不接受伪造记录跳过路径校验或伪造 source_id/sha256。
    source_id 若存在，还须与 sha256 派生值一致（register_source 的约定）。
    返回通过核对的原始 record（不重新登记，避免改变调用方已登记元数据）。
    """
    if not isinstance(source, dict):
        raise DistillError(
            "source_mismatch", "source 参数必须是登记记录 dict", {"source": str(type(source))}
        )
    try:
        resolved = _checked_resolved(
            Path(target), Path(root) if root is not None else None
        )
    except DistillError as exc:
        # 根包含/相对路径等违规统一收口为 source_mismatch，避免旁路语义泄漏。
        raise DistillError(
            "source_mismatch",
            f"source 记录与目标文件不一致（路径校验失败 {exc.code}）: {exc}",
            {"path": str(target), "reason_code": exc.code},
        ) from exc
    if not resolved.is_file():
        raise DistillError(
            "source_mismatch",
            f"source 记录与目标文件不一致（目标文件不存在）: {resolved}",
            {"path": str(resolved)},
        )
    stat = resolved.stat()
    _limit = _source_size_limit()
    if stat.st_size > _limit:
        raise DistillError(
            "source_too_large",
            f"来源文件过大（{stat.st_size} 字节，上限 {_limit} 字节），拒绝提取: {resolved}",
            {"path": str(resolved), "size": stat.st_size, "size_limit": _limit},
        )
    stored_path = source.get("path")
    if not isinstance(stored_path, str) or not stored_path.strip():
        raise DistillError(
            "source_mismatch",
            "source 记录缺少有效 path，无法核对目标文件",
            {"path": str(stored_path)},
        )
    try:
        stored_resolved = Path(stored_path).expanduser().resolve()
    except (OSError, RuntimeError) as exc:
        raise DistillError(
            "source_mismatch",
            f"source 记录 path 无法解析: {stored_path}",
            {"path": stored_path},
        ) from exc
    if stored_resolved != resolved:
        raise DistillError(
            "source_mismatch",
            "source 记录 path 解析后与目标文件不一致，拒绝伪造记录",
            {"path": str(target), "source_path": stored_path},
        )
    stored_sha = source.get("sha256")
    if not isinstance(stored_sha, str) or not stored_sha.strip():
        raise DistillError(
            "source_mismatch",
            "source 记录缺少有效 sha256，无法核对目标文件",
            {"path": str(resolved)},
        )
    actual_sha = sha256_file(resolved)
    if actual_sha.lower() != stored_sha.strip().lower():
        raise DistillError(
            "source_mismatch",
            "source 记录 sha256 与目标文件实际哈希不一致，拒绝伪造记录",
            {"path": str(resolved)},
        )
    stored_id = source.get("source_id")
    if stored_id is not None and str(stored_id) != source_id_for_sha256(actual_sha):
        raise DistillError(
            "source_mismatch",
            "source 记录 source_id 与 sha256 派生值不一致，拒绝伪造记录",
            {"path": str(resolved), "source_id": str(stored_id)},
        )
    return source


def resolve_or_validate_source(
    target: Path | str,
    root: Path | str | None = None,
    source: dict | None = None,
) -> dict:
    """无 source 时登记；有 source 时必须通过 validate_source_record 核对。"""
    if source is None:
        return register_source(target, root=root)
    return validate_source_record(source, target, root=root)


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
    "MAX_SOURCE_SIZE_BYTES",
    "SOURCE_SIZE_LIMIT",
    "SOURCE_SIZE_LIMIT_BYTES",
    "STATUS_NEEDS_CONVERSION",
    "STATUS_REGISTERED",
    "STATUS_UNSUPPORTED",
    "SUPPORTED_FORMATS",
    "DistillError",
    "classify_format",
    "register_source",
    "register_sources",
    "resolve_or_validate_source",
    "source_id_for_sha256",
    "unsupported_sources",
    "validate_source_record",
]
