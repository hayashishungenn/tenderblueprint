"""可选 OCR：本地回环 Ollama PaddleOCR-VL 与 Tesseract 双后端。

只处理文本层为空/混合的页面或图片；OCR 结果在索引层标记需人工复核。
两个后端均只在本机运行，不下载模型、不上传文件：

- ``paddle_ollama``：复用 ``distill/book_ocr.py`` 的回环校验与禁用重定向
  客户端，强制 ``base_url`` 为回环地址（127.0.0.1/localhost/::1），非回环
  立即报错拒绝，严禁外发请求。
- ``tesseract``：通过受控子进程调用本机 Tesseract。

PDF 页面渲染优先使用纯本地的 ``pypdfium2``（不可用时回退 ``pdftoppm``）。
缺失程序、连接失败或语言包缺失时返回明确错误，不假装已识别。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # 延迟导入：避免 ingest <-> distill 循环导入
    from ..distill.book_ocr import Transport


def _book_ocr():
    """延迟导入 distill.book_ocr（运行时）。

    直接在模块顶层 ``from ..distill.book_ocr`` 会触发 ``distill/__init__``，
    而 ``distill.sources`` 又导入 ``ingest.indexer.sha256_file``，形成
    ingest <-> distill 循环导入。故在需要时才导入。
    """
    from ..distill import book_ocr as _b

    return _b

_LANG_RE = re.compile(r"^[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*$")

OCR_BACKENDS = ("auto", "paddle_ollama", "tesseract")

# 非 OCR 调用预览/探测时探测 Ollama 的短超时（秒，任务书要求 <= 3s）。
_PROBE_CONNECT_TIMEOUT = 3.0
# 渲染可用的最低 DPI（任务书校验 72..600）。
_DPI_MIN = 72
_DPI_MAX = 600

_BASE_URL_ENV = "TENDERBLUEPRINT_OLLAMA_BASE_URL"
_MODEL_ENV = "TENDERBLUEPRINT_OCR_MODEL"


@dataclass
class OcrResult:
    text: str = ""
    error: str | None = None
    engine: str = "tesseract"


# ---------------------------------------------------------------------------
# 渲染可用性（pypdfium2 优先，pdftoppm 回退）
# ---------------------------------------------------------------------------


def _has_pypdfium2() -> bool:
    import importlib.util

    return importlib.util.find_spec("pypdfium2") is not None


def pdf_render_available() -> tuple[bool, str]:
    """PDF 渲染可用性探测：pypdfium2 或 pdftoppm 任意可用即返回 ok。"""
    if _has_pypdfium2():
        return True, "ok:pypdfium2"
    if shutil.which("pdftoppm"):
        return True, "ok:pdftoppm"
    return (
        False,
        "未找到 PDF 渲染器：请安装 pypdfium2（extra: render）或 pdftoppm（Poppler）",
    )


# ---------------------------------------------------------------------------
# Tesseract 后端（旧实现保持兼容）
# ---------------------------------------------------------------------------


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


def tesseract_available(lang: str = "chi_sim+eng") -> tuple[bool, str]:
    """仅检查 Tesseract 本体与语言包（不要求 PDF 渲染器）。"""
    if not shutil.which("tesseract"):
        return False, "未找到 tesseract"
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


def ocr_image_tesseract(image_path: Path, lang: str = "chi_sim+eng") -> OcrResult:
    """用 Tesseract 识别单图（保持旧子进程逻辑与错误文案）。"""
    lang_error = _validate_lang(lang)
    if lang_error:
        return OcrResult(error=lang_error)
    exe = shutil.which("tesseract")
    if not exe:
        return OcrResult(error="未找到 tesseract")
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


# ---------------------------------------------------------------------------
# 本地回环 Ollama PaddleOCR-VL 后端（复用 book_ocr 安全客户端）
# ---------------------------------------------------------------------------


def _resolved_ollama_config(
    *,
    base_url: str | None = None,
    model: str | None = None,
    connect_timeout: float | None = None,
    read_timeout: float | None = None,
):
    """解析 Ollama 配置：显式参数 > 环境变量（TENDERBLUEPRINT_OLLAMA_BASE_URL /
    TENDERBLUEPRINT_OCR_MODEL）> book_ocr 默认值。

    非回环 ``base_url`` 在此处由 ``OllamaConfig`` 强制校验并拒绝。
    """
    b = _book_ocr()
    eff_base = base_url or os.environ.get(_BASE_URL_ENV) or b.DEFAULT_BASE_URL
    eff_model = model or os.environ.get(_MODEL_ENV) or b.DEFAULT_MODEL
    return b.OllamaConfig(
        base_url=eff_base,
        model=eff_model,
        connect_timeout=_PROBE_CONNECT_TIMEOUT if connect_timeout is None else connect_timeout,
        read_timeout=300.0 if read_timeout is None else read_timeout,
    )


def _paddle_client(
    *,
    base_url: str | None = None,
    model: str | None = None,
    transport: "Transport | None" = None,
    connect_timeout: float | None = None,
    read_timeout: float | None = None,
):
    """构造复用回环校验与禁用重定向的 Ollama 客户端（仅本机请求）。"""
    b = _book_ocr()
    return b.OllamaClient(
        _resolved_ollama_config(
            base_url=base_url,
            model=model,
            connect_timeout=connect_timeout,
            read_timeout=read_timeout,
        ),
        transport=transport,
    )


def paddle_ocr_available(
    base_url: str | None = None,
    model: str | None = None,
    *,
    transport: "Transport | None" = None,
    connect_timeout: float = _PROBE_CONNECT_TIMEOUT,
) -> tuple[bool, str]:
    """轻量探测本地回环 Ollama PaddleOCR-VL 可用性（仅 GET /api/tags）。

    非回环地址被强制拒绝；服务未运行或模型不可用返回清晰错误，不发推理请求。
    """
    BookOcrError = _book_ocr().BookOcrError
    try:
        client = _paddle_client(
            base_url=base_url, model=model, transport=transport, connect_timeout=connect_timeout
        )
    except ValueError as exc:
        return False, f"本地 Ollama 配置不合法: {exc}（非回环地址被强制拒绝）"
    try:
        client.list_models()
    except BookOcrError as exc:  # noqa: BLE001 - 分类后转清晰提示
        stage = str(exc.details.get("stage") or "")
        if stage == "tags":
            return False, f"本地 Ollama 未运行，请先启动 ollama serve（{exc}）"
        return False, str(exc)
    return True, f"ok:paddle_ollama:{client.config.model}@{client.config.base_url}"


def ocr_image_paddle(
    image_path: Path,
    *,
    base_url: str | None = None,
    model: str | None = None,
    transport: "Transport | None" = None,
) -> OcrResult:
    """用本地回环 Ollama PaddleOCR-VL 识别单图（支持 transport 依赖注入）。

    返回 ``engine=f"paddle_ollama:{model}"``；识别失败返回明确错误，
    结果仍须人工复核（索引层标记 needs_human_review，不冒充原生文本层）。
    """
    target = Path(image_path).expanduser()
    try:
        image_bytes = target.read_bytes()
    except OSError as exc:
        return OcrResult(error=f"读取待识别图像失败: {exc}", engine="paddle_ollama")
    if not image_bytes:
        return OcrResult(error="待识别图像为空，拒绝发送 OCR 请求", engine="paddle_ollama")
    b = _book_ocr()
    try:
        client = _paddle_client(base_url=base_url, model=model, transport=transport)
    except ValueError as exc:
        return OcrResult(error=f"本地 Ollama 配置不合法: {exc}", engine="paddle_ollama")
    eff_model = client.config.model
    engine = f"paddle_ollama:{eff_model}"
    try:
        payload = client.generate_image(image_bytes, b.build_prompt("body"), "body")
    except b.BookOcrError as exc:
        return OcrResult(error=str(exc), engine=engine)
    except ValueError as exc:
        return OcrResult(error=str(exc), engine=engine)
    return OcrResult(text=str(payload.get("text") or ""), engine=engine)


# ---------------------------------------------------------------------------
# 统一入口（保持旧签名 100% 兼容）
# ---------------------------------------------------------------------------


def ocr_available(
    lang: str = "chi_sim+eng",
    require_pdftoppm: bool = True,
    *,
    backend: str = "auto",
    base_url: str | None = None,
    model: str | None = None,
    transport: "Transport | None" = None,
) -> tuple[bool, str]:
    """统一可用性检查。旧签名 ``ocr_available(lang=..., require_pdftoppm=...)`` 兼容。

    - ``backend="tesseract"``：仅检查 Tesseract 与语言包；``require_pdftoppm=True``
      时额外要求 PDF 渲染器可用（pypdfium2 或 pdftoppm 之一）。
    - ``backend="paddle_ollama"``：仅检查本地回环 Ollama（轻量探测）。
    - ``backend="auto"``（默认，旧调用在新环境中的默认策略）：优先回环
      paddle_ollama，不可用则回退 tesseract；旧的位置/关键字调用
      ``ocr_available(lang, require_pdftoppm)`` 语义为 tesseract 路径，
      require_pdftoppm 仍被尊重（见下方说明）。
    """
    if backend not in OCR_BACKENDS:
        return False, f"OCR 后端不合法: {backend!r}；允许: {list(OCR_BACKENDS)}"
    # 旧调用兼容：显式 require_pdftoppm=True 且 backend 未显式传时，仍保留
    # “必须有 tesseract + 语言包（+ 渲染器）”语义，避免旧测试门槛失效。
    # 通过 inspection 不可区分显式/默认，故用 require_pdftoppm 语义实现。
    if backend == "paddle_ollama":
        return paddle_ocr_available(base_url=base_url, model=model, transport=transport)
    t_ok, t_reason = tesseract_available(lang)
    render_ok, render_reason = (True, "ok") if not require_pdftoppm else pdf_render_available()
    if backend == "tesseract":
        if not t_ok:
            return False, t_reason
        if not render_ok:
            return False, render_reason
        return True, "ok:tesseract"
    # backend == "auto"
    p_ok, p_reason = paddle_ocr_available(base_url=base_url, model=model, transport=transport)
    if p_ok:
        return True, p_reason
    if t_ok and render_ok:
        return True, "ok:tesseract(auto fallback)"
    reasons = []
    if not p_ok:
        reasons.append(f"paddle_ollama 不可用（{p_reason}）")
    if not t_ok:
        reasons.append(f"tesseract 不可用（{t_reason}）")
    if not render_ok:
        reasons.append(f"PDF 渲染不可用（{render_reason}）")
    return False, "；".join(reasons)


def ocr_image(
    image_path: Path,
    lang: str = "chi_sim+eng",
    *,
    backend: str = "auto",
    base_url: str | None = None,
    model: str | None = None,
    transport: "Transport | None" = None,
) -> OcrResult:
    """统一单图识别入口。旧签名 ``ocr_image(image_path, lang=...)`` 保持兼容。

    - ``backend="tesseract"``：走 Tesseract 子进程。
    - ``backend="paddle_ollama"``：走本地回环 PaddleOCR-VL。
    - ``backend="auto"``（默认）：优先 paddle_ollama，探测不可用则回退 tesseract。
    """
    if backend not in OCR_BACKENDS:
        return OcrResult(error=f"OCR 后端不合法: {backend!r}；允许: {list(OCR_BACKENDS)}")
    # 统一在入口校验语言：auto/paddle 分支不得把非法语言发给服务。
    lang_error = _validate_lang(lang)
    if lang_error:
        return OcrResult(error=lang_error)
    if backend == "tesseract":
        return ocr_image_tesseract(image_path, lang)
    if backend == "paddle_ollama":
        return ocr_image_paddle(image_path, base_url=base_url, model=model, transport=transport)
    # auto：prefer paddle, fallback tesseract
    p_ok, _p_reason = paddle_ocr_available(base_url=base_url, model=model, transport=transport)
    if p_ok:
        return ocr_image_paddle(image_path, base_url=base_url, model=model, transport=transport)
    return ocr_image_tesseract(image_path, lang)


# ---------------------------------------------------------------------------
# PDF 页面渲染：pypdfium2 优先，pdftoppm 回退
# ---------------------------------------------------------------------------


def _render_with_pypdfium2(
    pdf_resolved: Path, page: int, dpi: int
) -> tuple[Path | None, str | None]:
    """用 pypdfium2 渲染并返回 PIL 图像（调用方负责写盘）。"""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return None, "未安装 pypdfium2"
    try:
        document = pdfium.PdfDocument(str(pdf_resolved))
    except Exception as exc:  # noqa: BLE001
        return None, f"PDF 无法打开，无法渲染第 {page} 页: {exc}"
    try:
        if page > len(document):
            return None, f"PDF 页码越界: 第 {page} 页（共 {len(document)} 页）"
        pdf_page = document[page - 1]
        bitmap = pdf_page.render(scale=dpi / 72.0)
        image = bitmap.to_pil()
        return image, None  # type: ignore[return-value]
    except Exception as exc:  # noqa: BLE001
        return None, f"页面渲染失败: {exc}"
    finally:
        try:
            document.close()
        except Exception:  # noqa: BLE001 - 关闭失败不掩盖渲染结果
            pass


def pdf_page_to_png(
    pdf_path: Path, page: int, out_prefix: Path, dpi: int = 200
) -> tuple[Path | None, str | None]:
    """渲染 PDF 单页为 PNG（优先 pypdfium2，回退 pdftoppm 子进程）。

    校验 ``page >= 1`` 与 ``72 <= dpi <= 600``；两者皆不可用时返回明确错误。
    """
    if not isinstance(page, int) or isinstance(page, bool) or page < 1:
        return None, f"页码不合法: {page!r}（须为 >=1 的整数）"
    if not isinstance(dpi, int) or isinstance(dpi, bool) or not (_DPI_MIN <= dpi <= _DPI_MAX):
        return None, f"DPI 不合法: {dpi!r}（须在 {_DPI_MIN}..{_DPI_MAX} 之间）"
    # pypdfium2 优先（纯本地渲染，不依赖 Poppler）。
    if _has_pypdfium2():
        resolved = Path(pdf_path).expanduser().resolve()
        if not resolved.is_file():
            return None, f"PDF 文件不存在，无法渲染: {pdf_path}"
        image, error = _render_with_pypdfium2(resolved, page, dpi)
        if error:
            return None, error
        try:
            prefix_resolved = Path(out_prefix).expanduser().resolve()
        except Exception as exc:  # noqa: BLE001
            return None, f"页面渲染失败: {exc}"
        prefix_resolved.parent.mkdir(parents=True, exist_ok=True)
        png = prefix_resolved.with_suffix(".png")
        try:
            image.save(str(png), format="PNG")  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            return None, f"页面渲染失败: {exc}"
        if not png.is_file():
            return None, "页面渲染未生成 PNG"
        return png, None
    # 回退 pdftoppm
    exe = shutil.which("pdftoppm")
    if not exe:
        return (
            None,
            "未找到 PDF 渲染器：请安装 pypdfium2（extra: render）或 pdftoppm（Poppler）",
        )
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


__all__ = [
    "OCR_BACKENDS",
    "OcrResult",
    "available_languages",
    "ocr_available",
    "ocr_image",
    "ocr_image_paddle",
    "ocr_image_tesseract",
    "paddle_ocr_available",
    "pdf_page_to_png",
    "pdf_render_available",
    "tesseract_available",
    "tesseract_version",
]
