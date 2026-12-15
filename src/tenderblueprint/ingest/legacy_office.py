"""旧版二进制 Office（.doc/.ppt/.xls）→ 现代 OOXML 的本地隔离转换。

通过本机 LibreOffice Headless（``soffice``）完成转换，不下载、不联网、
不安装任何可选依赖。转换产物写入调用方给定的缓存目录
（索引链路为 ``analysis/converted/``），原文件（``input/``）只读不改动。

安全与隔离要点：

- 每次调用使用独立临时 ``UserInstallation`` 环境（``-env:UserInstallation``），
  避免与用户已打开的 LibreOffice 实例冲突或互斥锁；
- 源路径、输出目录与临时目录全部 ``resolve()`` 后传入，单参数不含前导
  ``-``，杜绝选项注入；
- 转换前先按源文件 SHA-256 命中缓存（非空产物直接复用，不重复启动）；
- 转换产物先写入临时隔离目录，校验非空后再原子替换到缓存目录，
  临时目录在 ``finally`` 中清理；
- 探测不到 LibreOffice、超时、非零退出或产物为空时返回结构化错误，
  绝不假装成功、绝不改动源文件。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

# 旧版二进制 Office → 现代 OOXML 扩展名映射（小写无点）。
LEGACY_OFFICE_MAP: dict[str, str] = {".doc": "docx", ".ppt": "pptx", ".xls": "xlsx"}

CONVERTER_NAME = "libreoffice"

_SOFFICE_ENV = "TENDERBLUEPRINT_SOFFICE_BIN"
_WINDOWS_SOFFICE_PATHS = (
    Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
    Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
)

__all__ = [
    "CONVERTER_NAME",
    "LEGACY_OFFICE_MAP",
    "ConvertResult",
    "convert_legacy_office",
    "find_soffice",
    "legacy_office_available",
]


@dataclass
class ConvertResult:
    """单次转换的结构化结果（失败时 ``path is None`` 且 ``error`` 非空）。"""

    path: Path | None = None
    error: str | None = None
    converter: str = CONVERTER_NAME
    cached: bool = False


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_soffice() -> str | None:
    """定位本机 ``soffice`` 可执行文件，找不到返回 ``None``。

    查找顺序：环境变量 ``TENDERBLUEPRINT_SOFFICE_BIN`` →
    ``shutil.which("soffice")`` / ``shutil.which("libreoffice")`` →
    Windows 标准安装路径。环境变量指向不存在或非文件路径时视为未配置，
    继续向后查找（不把失效值当作可用程序）。
    """
    env_bin = os.environ.get(_SOFFICE_ENV, "").strip()
    if env_bin:
        candidate = Path(env_bin).expanduser()
        if candidate.is_file():
            return str(candidate.resolve())
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in _WINDOWS_SOFFICE_PATHS:
        if candidate.is_file():
            return str(candidate)
    return None


def legacy_office_available() -> tuple[bool, str]:
    """报告本机 LibreOffice 可用状态，返回 ``(可用, 状态说明)``。

    说明文本在可用时为 ``ok:libreoffice:<路径>``，不可用时为缺失原因
    （供 ``doctor`` 作为 warn 项展示）。
    """
    exe = find_soffice()
    if exe:
        return True, f"ok:{CONVERTER_NAME}:{exe}"
    return (
        False,
        "未找到 LibreOffice（soffice），旧版 .doc/.ppt/.xls 无法通过 "
        "--convert-legacy 自动转换；请安装 LibreOffice 或设置 "
        "TENDERBLUEPRINT_SOFFICE_BIN",
    )


def convert_legacy_office(
    src_path: Path,
    out_dir: Path,
    *,
    soffice_bin: str | None = None,
    timeout: int = 120,
) -> ConvertResult:
    """将旧版 Office 文件转换到缓存目录，返回结构化结果。

    ``out_dir`` 为缓存根目录；产物落在
    ``<out_dir>/<sha256[:16]>/<stem>.<target_ext>``（源文件未改动的
    前提下按内容哈希复用）。``soffice_bin`` 显式指定可执行文件时优先
    使用，未指定时走 ``find_soffice`` 探测顺序。

    不支持的扩展名直接拒绝（返回错误而非抛异常），缺失 LibreOffice、
    子进程超时/非零退出或产物为空均返回 ``path=None`` 的结构化错误。
    """
    src = Path(src_path).expanduser().resolve()
    suffix = src.suffix.lower()
    target_ext = LEGACY_OFFICE_MAP.get(suffix)
    if target_ext is None:
        return ConvertResult(
            error=f"不支持的旧版 Office 扩展名: {suffix or '未知'}（支持 .doc/.ppt/.xls）"
        )
    try:
        digest = _sha256_file(src)
    except OSError as exc:
        return ConvertResult(error=f"读取源文件失败: {exc}")
    cache_dir = Path(out_dir).expanduser().resolve() / digest[:16]
    cached_path = cache_dir / f"{src.stem}.{target_ext}"
    if cached_path.is_file() and cached_path.stat().st_size > 0:
        return ConvertResult(path=cached_path, cached=True)

    exe = str(Path(soffice_bin).expanduser().resolve()) if soffice_bin else find_soffice()
    if not exe:
        return ConvertResult(
            error=(
                "未找到 LibreOffice（soffice），无法转换旧版 Office 文件；"
                "请安装 LibreOffice 或设置 TENDERBLUEPRINT_SOFFICE_BIN"
            )
        )

    tmp_root = Path(tempfile.mkdtemp(prefix="tb-legacy-office-"))
    try:
        # profile 布局须为 .../user：直接以空目录/两段路径作
        # UserInstallation 在部分环境首次启动会挂起（实测 2026-12-15），
        # 预建 user 子目录并加 --invisible 与三斜杠 file URL 后可正常转换。
        profile_dir = (tmp_root / "profile" / "user").resolve()
        conv_dir = (tmp_root / "converted").resolve()
        profile_dir.mkdir(parents=True, exist_ok=True)
        conv_dir.mkdir(parents=True, exist_ok=True)
        user_installation = "file:///" + profile_dir.as_posix()
        cmd = [
            exe,
            f"-env:UserInstallation={user_installation}",
            "--headless",
            "--invisible",
            "--norestore",
            "--convert-to",
            target_ext,
            "--outdir",
            str(conv_dir),
            str(src),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return ConvertResult(error=f"LibreOffice 转换超时（{timeout}s）: {src.name}")
        except OSError as exc:
            return ConvertResult(error=f"LibreOffice 进程启动失败: {exc}")
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            suffix_text = f"：{detail[0].strip()}" if detail else ""
            return ConvertResult(
                error=f"LibreOffice 转换失败（退出码 {proc.returncode}）{suffix_text}"
            )
        produced = conv_dir / f"{src.stem}.{target_ext}"
        if not produced.is_file() or produced.stat().st_size == 0:
            return ConvertResult(error="LibreOffice 未生成有效的转换产物（产物缺失或为空）")
        cache_dir.mkdir(parents=True, exist_ok=True)
        staging = cache_dir / f".tmp-{src.stem}.{target_ext}.part"
        shutil.copy2(produced, staging)
        os.replace(staging, cached_path)
        return ConvertResult(path=cached_path)
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
