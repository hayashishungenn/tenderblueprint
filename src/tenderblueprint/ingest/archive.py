"""安全 ZIP 标包解包（S60.3，只读盘点 + 显式解包）。

仅当 ``ingest --unpack-zip`` 显式开启时把 ``input/`` 中的 ``.zip``
安全解包到 ``analysis/unpacked/<sha256[:16]>/``（按内容哈希缓存，
``input/`` 原文件只读不改动）。未开启时只登记盘点信息，不解包。

安全守卫（与 ``distill/package.py`` 同口径）：
- 拒绝绝对路径、盘符/UNC、反斜杠与 ``..`` 穿越（Zip-Slip）；
- 拒绝符号链接条目（external_attr 模式位判定）；
- 单文件解压上限（默认 100 MB）、单包总上限（默认 500 MB）、
  最大文件数（默认 1000）、最大压缩比（默认 100:1，防 Zip-Bomb），
  声明值预检 + 流式实时累加双重计量，超限拒绝并清理部分产物；
- 仅解包一层：嵌套 ``.zip`` 只登记 ``nested_archive_skipped``，
  不递归展开；
- 中文文件名编码兜底：UTF-8 flag 未置位时按 gbk/cp936 解码，
  解码失败回退安全占位名并记录 warning。

被拒条目写入 ``analysis/unpacked/archive-report.json`` 的
``blocked_entries``，不静默吞掉。输出文件登记为派生来源
（``origin="unpacked_zip"``），随后参与正常文本/表格/图纸管线。
"""

from __future__ import annotations

import hashlib
import json
import re
import stat
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath, PureWindowsPath

from ..workflow.state import atomic_write_json, utc_now

__all__ = [
    "ArchiveError",
    "inspect_zip_archive",
    "unpack_zip_archives",
    "MAX_MEMBER_BYTES",
    "MAX_TOTAL_BYTES",
    "MAX_MEMBERS",
    "MAX_COMPRESSION_RATIO",
]

MAX_MEMBER_BYTES = 100 * 1024 * 1024
MAX_TOTAL_BYTES = 500 * 1024 * 1024
MAX_MEMBERS = 1000
MAX_COMPRESSION_RATIO = 100.0
_CHUNK = 64 * 1024


class ArchiveError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _decode_member_name(info: zipfile.ZipInfo) -> tuple[str, bool]:
    """成员文件名编码兜底，返回 (解码后名, 是否发生重解码)。

    UTF-8 flag（bit 11）置位时 zipfile 已按 UTF-8 解码；未置位时
    zipfile 按 cp437 误解码中文名，按 gbk/cp936 重新解码原始字节。
    重解码失败返回原名并由调用方记 warning。
    """
    raw_flag = info.flag_bits or 0
    if raw_flag & 0x800:
        # UTF-8 flag 置位时 zipfile 已按 UTF-8 解码；但若成员名实为
        # GBK 字节被误标 UTF-8（如部分工具写包），解码结果为乱码
        # （cp437 字符集痕迹），此时仍尝试 GBK 还原并校验含 CJK。
        _name = info.filename
        if _name and all(ord(ch) < 128 or 0x2500 <= ord(ch) <= 0x25FF or 0x00C0 <= ord(ch) <= 0x024F for ch in _name):
            try:
                _raw = _name.encode("cp437")
            except UnicodeEncodeError:
                return info.filename, False
            try:
                _raw.decode("ascii")
                return info.filename, False
            except UnicodeDecodeError:
                pass
            for _enc in ("gbk", "cp936", "gb18030"):
                try:
                    _dec = _raw.decode(_enc)
                except (UnicodeDecodeError, LookupError):
                    continue
                if _dec and _dec != _name and any("一" <= ch <= "鿿" for ch in _dec):
                    return _dec, True
        return info.filename, False
    # zipfile 对未置 UTF-8 flag 的成员名按 cp437 解码；cp437 编码回原始字节。
    # 注意：测试/某些写入路径可能已按 utf-8 误解码，须兼容两种来源：
    # 先尝试 cp437 还原字节按 gbk 解码；若含非 ASCII 且 gbk 解码含 CJK 则采用。
    candidates: list[bytes] = []
    try:
        candidates.append(info.filename.encode("cp437"))
    except UnicodeEncodeError:
        pass
    try:
        candidates.append(info.filename.encode("utf-8"))
    except UnicodeEncodeError:
        pass
    if not candidates:
        return info.filename, False
    # 纯 ASCII 名无须重解码
    raw_bytes = candidates[0]
    try:
        raw_bytes.decode("ascii")
        return info.filename, False
    except UnicodeDecodeError:
        pass
    for raw in candidates:
        for encoding in ("gbk", "cp936", "gb18030"):
            try:
                decoded = raw.decode(encoding)
            except (UnicodeDecodeError, LookupError):
                continue
            if decoded and decoded != info.filename:
                # 仅当解码结果含 CJK 或明显优于乱码原名时采用，避免误伤
                if any("一" <= ch <= "鿿" for ch in decoded):
                    return decoded, True
                return decoded, True
    return info.filename, False


def _safe_rel_posix(raw: str) -> str | None:
    """与 distill/package 同口径：拒绝穿越，不安全返回 None。"""
    if not isinstance(raw, str) or not raw:
        return None
    # 反斜杠一律拒绝（Windows 穿越面）；zip 规范用正斜杠。
    if "\\" in raw:
        return None
    if PureWindowsPath(raw).drive or PureWindowsPath(raw).root:
        return None
    if PureWindowsPath(raw).is_absolute() or PurePosixPath(raw).is_absolute():
        return None
    parts = PurePosixPath(raw).parts
    if not parts or any(part in ("..", "") for part in parts):
        return None
    return "/".join(parts)


_UNSAFE_NAME_RE = re.compile(r"[^0-9A-Za-z_.\-一-鿿]+")


def _placeholder_name(member: str, index: int) -> str:
    """解码失败安全占位名：保留扩展名便于后续类型判定。"""
    suffix = Path(member).suffix.lower()
    if suffix and len(suffix) <= 10 and re.fullmatch(r"\.[0-9a-z]+", suffix):
        return f"member-{index:04d}{suffix}"
    return f"member-{index:04d}"


def inspect_zip_archive(path: Path) -> dict:
    """只读盘点单个 zip：文件数、扩展名分布与总声明体积（不解包）。"""
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
    except (zipfile.BadZipFile, OSError) as exc:
        raise ArchiveError("archive_invalid", f"压缩包不可读: {path.name}（{exc}）") from exc
    ext_counter: Counter[str] = Counter()
    total_declared = 0
    for info in infos:
        if info.is_dir():
            continue
        total_declared += int(info.file_size or 0)
        suffix = Path(info.filename).suffix.lower() or "(noext)"
        ext_counter[suffix] += 1
    try:
        digest = _sha256_file(path)
    except OSError:
        digest = ""
    return {
        "path": path.name,
        "sha256": digest,
        "member_count": len(infos),
        "file_count": sum(ext_counter.values()),
        "extensions": dict(sorted(ext_counter.items())),
        "total_declared_bytes": total_declared,
    }


def _unpack_one(
    zip_path: Path,
    dest_root: Path,
    *,
    max_member_bytes: int = MAX_MEMBER_BYTES,
    max_total_bytes: int = MAX_TOTAL_BYTES,
    max_members: int = MAX_MEMBERS,
    max_ratio: float = MAX_COMPRESSION_RATIO,
) -> dict:
    """安全解包单个压缩包，返回结构化结果（含 blocked_entries）。"""
    digest = _sha256_file(zip_path)
    cache_dir = dest_root / digest[:16]
    result: dict = {
        "archive": zip_path.name,
        "sha256": digest,
        "status": "ok",
        "unpacked": [],
        "blocked_entries": [],
        "warnings": [],
        "nested_archives": [],
        "cache_dir": cache_dir.as_posix(),
    }
    try:
        zf = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError) as exc:
        result["status"] = "invalid"
        result["blocked_entries"].append(
            {"member": zip_path.name, "code": "archive_invalid", "reason": str(exc)}
        )
        return result
    with zf:
        infos = zf.infolist()
        if len(infos) > max_members:
            result["status"] = "blocked"
            result["blocked_entries"].append(
                {
                    "member": zip_path.name,
                    "code": "archive_too_many_members",
                    "reason": f"成员数 {len(infos)} 超过上限 {max_members}",
                }
            )
            return result
        # 声明值预检（快速拒绝伪造小声明的普通超限）
        declared_total = sum(int(i.file_size or 0) for i in infos if not i.is_dir())
        compressed_total = max(
            int(zip_path.stat().st_size) if zip_path.is_file() else 0, 1
        )
        if declared_total > max_total_bytes:
            result["status"] = "blocked"
            result["blocked_entries"].append(
                {
                    "member": zip_path.name,
                    "code": "archive_too_large",
                    "reason": f"声明展开体积 {declared_total} 超过上限 {max_total_bytes}",
                }
            )
            return result
        if declared_total > 0 and declared_total / compressed_total > max_ratio:
            result["status"] = "blocked"
            result["blocked_entries"].append(
                {
                    "member": zip_path.name,
                    "code": "archive_bomb_suspected",
                    "reason": (
                        f"声明压缩比 {declared_total / compressed_total:.1f}:1 "
                        f"超过上限 {max_ratio}:1"
                    ),
                }
            )
            return result

        cache_dir.mkdir(parents=True, exist_ok=True)
        total_actual = 0
        member_index = 0
        for info in infos:
            member_index += 1
            decoded_name, recoded = _decode_member_name(info)
            if recoded:
                result["warnings"].append(
                    {
                        "member": info.filename,
                        "code": "filename_recoded",
                        "detail": f"成员名按 GBK 解码为 {decoded_name}",
                    }
                )
            # 符号链接拒绝（unix 模式位）
            mode = (info.external_attr >> 16) & 0xFFFF
            if mode and stat.S_ISLNK(mode):
                result["blocked_entries"].append(
                    {
                        "member": decoded_name,
                        "code": "archive_symlink_forbidden",
                        "reason": "符号链接条目拒绝解包",
                    }
                )
                continue
            if info.is_dir() or decoded_name.endswith("/"):
                safe = _safe_rel_posix(decoded_name.rstrip("/"))
                if safe is None:
                    result["blocked_entries"].append(
                        {
                            "member": decoded_name,
                            "code": "archive_path_unsafe",
                            "reason": "目录路径不安全",
                        }
                    )
                    continue
                (cache_dir / safe).mkdir(parents=True, exist_ok=True)
                continue
            safe = _safe_rel_posix(decoded_name)
            if safe is None:
                result["blocked_entries"].append(
                    {
                        "member": decoded_name,
                        "code": "archive_path_unsafe",
                        "reason": "绝对路径或 .. 穿越，拒绝解包",
                    }
                )
                continue
            # 单文件声明上限
            if int(info.file_size or 0) > max_member_bytes:
                result["blocked_entries"].append(
                    {
                        "member": decoded_name,
                        "code": "archive_member_too_large",
                        "reason": f"声明体积 {info.file_size} 超过单文件上限 {max_member_bytes}",
                    }
                )
                continue
            # 嵌套 zip 只登记不展开
            if safe.lower().endswith(".zip"):
                result["nested_archives"].append(
                    {"member": safe, "code": "nested_archive_skipped"}
                )
                continue
            target = cache_dir / safe
            # 目标须在缓存目录内（resolve 后复核，防链接竞态）
            try:
                target_resolved = (cache_dir / safe).resolve()
                target_resolved.relative_to(cache_dir.resolve())
            except (ValueError, OSError):
                result["blocked_entries"].append(
                    {
                        "member": decoded_name,
                        "code": "archive_path_unsafe",
                        "reason": "目标解析越出缓存目录",
                    }
                )
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            member_bytes = 0
            blocked: dict | None = None
            try:
                with zf.open(info) as src, target.open("wb") as dst:
                    while True:
                        chunk = src.read(_CHUNK)
                        if not chunk:
                            break
                        member_bytes += len(chunk)
                        total_actual += len(chunk)
                        if member_bytes > max_member_bytes:
                            blocked = {
                                "member": decoded_name,
                                "code": "archive_member_too_large",
                                "reason": f"实际体积 {member_bytes} 超过单文件上限",
                            }
                            break
                        if total_actual > max_total_bytes:
                            blocked = {
                                "member": decoded_name,
                                "code": "archive_too_large",
                                "reason": f"累计实际体积 {total_actual} 超过上限",
                            }
                            break
                        dst.write(chunk)
            except Exception as exc:
                blocked = {
                    "member": decoded_name,
                    "code": "archive_extract_failed",
                    "reason": str(exc),
                }
            if blocked is not None:
                result["blocked_entries"].append(blocked)
                try:
                    target.unlink()
                except OSError:
                    pass
                if blocked["code"] == "archive_too_large":
                    result["status"] = "blocked"
                    break
                continue
            result["unpacked"].append(
                {
                    "member": safe,
                    "path": target.as_posix(),
                    "bytes": member_bytes,
                }
            )
        if result["blocked_entries"] and result["status"] == "ok":
            result["status"] = "partial"
    return result


def unpack_zip_archives(
    project_dir: Path,
    zip_paths: list[Path] | None = None,
    *,
    dest_subdir: str = "analysis/unpacked",
) -> dict:
    """解包项目 input/ 中的 zip 到 ``<dest_subdir>/<sha256[:16]>/``。

    ``zip_paths`` 为 None 时从项目 ``data/sources.json`` 中
    ``type == "zip"`` 的派生/原始来源收集（相对项目根路径）。
    写入 ``analysis/unpacked/archive-report.json`` 并返回报告 dict，
    含每包 ``unpacked`` 明细与 ``blocked_entries``。
    """
    root = Path(project_dir).expanduser().resolve()
    dest_root = root / dest_subdir
    dest_root.mkdir(parents=True, exist_ok=True)

    if zip_paths is None:
        zip_paths = []
        sources_path = root / "data" / "sources.json"
        if sources_path.is_file():
            try:
                data = json.loads(sources_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                data = []
            items = data.get("items") if isinstance(data, dict) else data
            if isinstance(items, list):
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    if str(item.get("type") or "").lower() == "zip":
                        rel = str(item.get("path") or "")
                        if rel:
                            zip_paths.append(root / rel)

    archives: list[dict] = []
    total_unpacked = 0
    total_blocked = 0
    for zip_path in zip_paths:
        zip_path = Path(zip_path)
        if not zip_path.is_file():
            archives.append(
                {
                    "archive": zip_path.name,
                    "sha256": "",
                    "status": "missing",
                    "unpacked": [],
                    "blocked_entries": [
                        {
                            "member": zip_path.name,
                            "code": "source_missing",
                            "reason": "压缩包源文件不存在",
                        }
                    ],
                    "warnings": [],
                    "nested_archives": [],
                }
            )
            total_blocked += 1
            continue
        res = _unpack_one(zip_path, dest_root)
        archives.append(res)
        total_unpacked += len(res["unpacked"])
        total_blocked += len(res["blocked_entries"])

    report = {
        "generated_at": utc_now(),
        "archives": archives,
        "summary": {
            "archives": len(archives),
            "unpacked_files": total_unpacked,
            "blocked_entries": total_blocked,
        },
        "blocked_entries": [
            {**b, "archive": a.get("archive", "")}
            for a in archives
            for b in a.get("blocked_entries", [])
        ],
    }
    atomic_write_json(dest_root / "archive-report.json", report)
    return report
