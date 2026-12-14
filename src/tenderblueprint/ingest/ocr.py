"""可选 OCR：Tesseract + pdftoppm。

只处理文本层为空/混合的页面或图片；OCR 结果标记为需人工复核。
两个外部程序均通过受控子进程调用，不下载模型、不上传文件。
缺失程序或语言包时返回明确错误，不假装已识别。
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

_LANG_RE = re.compile(r"^[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*$")


@dataclass
class OcrResult:
    text: str = ""
    error: str | None = None
    engine: str = "tesseract"


def tesseract_version() -> str | None:
    exe = shutil.which("tesseract")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15
        )
        return (out.stdout or out.stderr).strip().splitlines()[0]
    except Exception:
        return None


def available_languages() -> list[str]:
    exe = shutil.which("tesseract")
    if not exe:
        return []
    try:
        out = subprocess.run(
            [exe, "--list-langs"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15
        )
        lines = (out.stdout or out.stderr).splitlines()
        return [line.strip() for line in lines[1:] if line.strip()]
    except Exception:
        return []


def ocr_available(
    lang: str = "chi_sim+eng", require_pdftoppm: bool = True
) -> tuple[bool, str]:
    if not shutil.which("tesseract"):
        return False, "未找到 tesseract"
    if require_pdftoppm and not shutil.which("pdftoppm"):
        return False, "未找到 pdftoppm（Poppler）"
    langs = set(available_languages())
    need = [x for x in lang.split("+") if x not in langs]
    if need:
        return False, f"Tesseract 缺少语言包: {', '.join(need)}"
    return True, "ok"


def _validate_lang(lang: str) -> str | None:
    """lang 白名单校验（R2.3.17）：防前导 ``-`` 选项注入（如 ``--psm``）。"""
    if not lang or not _LANG_RE.fullmatch(lang):
        return f"OCR 语言参数不合法: {lang!r}（须字母/数字/下划线与 + 分隔）"
    return None


def ocr_image(image_path: Path, lang: str = "chi_sim+eng") -> OcrResult:
    exe = shutil.which("tesseract")
    if not exe:
        return OcrResult(error="未找到 tesseract")
    lang_error = _validate_lang(lang)
    if lang_error:
        return OcrResult(error=lang_error)
    try:
        resolved = Path(image_path).expanduser().resolve()
        out = subprocess.run(
            [exe, str(resolved), "stdout", "-l", lang, "--psm", "3"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except Exception as exc:
        return OcrResult(error=f"OCR 调用失败: {exc}")
    if out.returncode != 0:
        return OcrResult(error=(out.stderr or "tesseract 返回非零退出码")[:300])
    return OcrResult(text=out.stdout or "", engine="tesseract")


def pdf_page_to_png(
    pdf_path: Path, page: int, out_prefix: Path, dpi: int = 200
) -> tuple[Path | None, str | None]:
    exe = shutil.which("pdftoppm")
    if not exe:
        return None, "未找到 pdftoppm（Poppler）"
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    try:
        pdf_resolved = Path(pdf_path).expanduser().resolve()
        prefix_resolved = Path(out_prefix).expanduser().resolve()
        result = subprocess.run(
            [
                exe,
                "-f",
                str(page),
                "-l",
                str(page),
                "-r",
                str(dpi),
                "-png",
                "-singlefile",
                str(pdf_resolved),
                str(prefix_resolved),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except Exception as exc:
        return None, f"页面渲染失败: {exc}"
    if result.returncode != 0:
        return None, (result.stderr or "pdftoppm 返回非零退出码")[:300]
    png = Path(out_prefix).expanduser().resolve().with_suffix(".png")
    if not png.exists():
        return None, "页面渲染未生成 PNG"
    return png, None
