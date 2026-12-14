"""S29 本地书籍 OCR：Ollama 回环客户端、渲染分块、断点队列与质量报告。

边界（与任务书 S29 一致）：
- 只调用本机回环 Ollama 的指定视觉模型（默认
  ``AuditAid/PaddleOCR-VL-1.8-GGUF:latest``）；不自动下载、不切换模型、
  不上传到外部服务。模型缺失或无 vision 能力 → ``ocr_model_unavailable``。
- 渲染：正文 200 dpi 起步，细小标注 / 图注 / 表格 / 公式局部 300 dpi；
  按像素预算分块并留重叠。坐标来自渲染裁切框（已验证布局），模型未给
  置信度一律留空（``None``），禁止编造。
- 跨页续表只在表头 / 单位 / 上下文匹配时连接；无法辨认的引线、剖切、
  标高、尺寸一律标待核，禁止按像素反推实际尺寸。
- 队列单页串行起步；缓存键含文件哈希、页号、区域、渲染参数、模型与
  提示版本；临时文件校验后原子落盘；中断恢复不重复调用已通过页；
  单页重试至多 2 次，持续失败隔离。页状态只写共享契约状态，未知状态
  报错（见 ``book_contracts.page_status_counts``）。
- 真实页图 / 识别文本只写调用方给定的私有目录，本模块不写死任何
  本机真实路径，不打印识别原文到日志。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import statistics
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .book_contracts import (
    BOOK_CONTRACT_VERSION,
    PAGE_STATUSES,
    block_id as contract_block_id,
    page_id as contract_page_id,
    page_status_counts,
)

# ---------------------------------------------------------------------------
# 错误与常量
# ---------------------------------------------------------------------------

PROMPT_VERSION = "book-ocr-prompt/1"
RENDERER_VERSION = "book-ocr-render/1"
CACHE_SCHEMA_VERSION = "book-ocr-cache/1"
STATE_SCHEMA_VERSION = "book-ocr-state/1"
MAX_RETRIES = 2  # 单页失败最多重试 2 次（不含首次尝试）

DEFAULT_MODEL = "AuditAid/PaddleOCR-VL-1.8-GGUF:latest"
DEFAULT_BASE_URL = "http://127.0.0.1:11434"

TASK_TYPES: tuple[str, ...] = ("body", "caption", "table", "formula")

# 任务 -> 默认 dpi：正文 200 起步，细小标注类局部 300。
TASK_DEFAULT_DPI: dict[str, int] = {
    "body": 200,
    "caption": 300,
    "table": 300,
    "formula": 300,
}

# 无法按像素反推尺寸的标注类别关键词（命中即待核）。
_UNREADABLE_DIMENSION_HINTS = ("引线", "剖切", "标高", "尺寸线", "指引线")


class BookOcrError(RuntimeError):
    """书籍 OCR 错误，``code`` 取共享契约错误码（附加内部类别见 details）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _require_page_status(status: str) -> str:
    """校验页状态在契约内，未知状态直接报错（不写盘）。"""
    if status not in PAGE_STATUSES:
        raise ValueError(f"未知页状态: {status!r}；允许: {list(PAGE_STATUSES)}")
    return status


# ---------------------------------------------------------------------------
# 提示词模板（四类任务分别模板）
# ---------------------------------------------------------------------------

_TASK_INSTRUCTIONS: dict[str, str] = {
    "body": (
        "你是文档文字识别助手。请逐行转录本页（或本区域）的全部印刷文字，"
        "保持阅读顺序；标题、段落分行输出，不要改写、不要翻译、不要补写看不清的内容。"
        "看不清的字用 □ 占位并在行末标注【待核】。页眉页脚照常转录。"
    ),
    "caption": (
        "你是文档图注识别助手。请只转录图中图号、图题与相邻注释文字，"
        "保持图号与图题在同一行；不要描述图像内容，不要推测尺寸。"
        "看不清的字符用 □ 占位并标注【待核】。"
    ),
    "table": (
        "你是文档表格识别助手。请把表格转录为 Markdown 表格：表头单独一行，"
        "单元格用 | 分隔，保持行列对应与合并单元格的覆盖关系；"
        "表下注释（注、备注）另起行原样转录。不要补齐看不清的数值，看不清用 □ 占位。"
    ),
    "formula": (
        "你是文档公式识别助手。请把公式转录为 LaTeX 数学式（$...$），"
        "公式编号单独标注；上下标、正负号、≤ ≥ ± Φ 等符号不得省略或改写。"
        "看不清的符号用 □ 占位并标注【待核】。"
    ),
}


def build_prompt(task_type: str, *, region_label: str = "") -> str:
    """按任务类型生成提示词；未知任务直接报错，不回退到正文模板。"""
    if task_type not in _TASK_INSTRUCTIONS:
        raise ValueError(f"未知 OCR 任务类型: {task_type!r}；允许: {list(TASK_TYPES)}")
    label = f"（区域：{region_label}）" if region_label else ""
    return f"{_TASK_INSTRUCTIONS[task_type]}{label}\n只需输出转录文本，不要输出解释。"


# ---------------------------------------------------------------------------
# 渲染参数与像素预算分块
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RenderParams:
    """渲染参数（进入缓存键，参数变化即视为新结果，不复用旧缓存）。"""

    dpi: int = 200
    detail_dpi: int = 300
    max_pixels: int = 4_192_304  # 约 2048x2048 像素预算，超出分块
    overlap_ratio: float = 0.08  # 分块重叠比例（按边长取整）
    renderer_version: str = RENDERER_VERSION

    def to_dict(self) -> dict:
        return {
            "dpi": self.dpi,
            "detail_dpi": self.detail_dpi,
            "max_pixels": self.max_pixels,
            "overlap_ratio": self.overlap_ratio,
            "renderer_version": self.renderer_version,
        }


@dataclass(frozen=True)
class Tile:
    """渲染裁切块：原图像素坐标 + PIL 裁切图（坐标系已验证，可由裁切框复现）。"""

    index: int
    box_px: tuple[int, int, int, int]  # (x0, top, x1, bottom)，原图坐标
    image: object  # PIL.Image.Image（裁切图）
    region_label: str = ""

    @property
    def width_px(self) -> int:
        return self.box_px[2] - self.box_px[0]

    @property
    def height_px(self) -> int:
        return self.box_px[3] - self.box_px[1]

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "box_px": list(self.box_px),
            "region_label": self.region_label,
            "width_px": self.width_px,
            "height_px": self.height_px,
        }


def tile_boxes(
    width_px: int, height_px: int, params: RenderParams
) -> list[tuple[int, int, int, int]]:
    """按像素预算切分整页：先纵向切分，再横向切分，块间留重叠。

    纯函数（不依赖 PIL），合成测试可直接覆盖旋转/双页/双栏等尺寸。
    """
    if width_px < 1 or height_px < 1:
        raise ValueError("图像宽高必须为正整数")
    if width_px * height_px <= params.max_pixels:
        return [(0, 0, width_px, height_px)]
    overlap = max(1, int(min(width_px, height_px) * params.overlap_ratio))
    # 纵向条带高度：使单带像素数 <= 预算（横向再按需切分）。
    band_h = max(1, min(height_px, params.max_pixels // width_px))
    boxes: list[tuple[int, int, int, int]] = []
    top = 0
    while top < height_px:
        bottom = min(height_px, top + band_h)
        left = 0
        while left < width_px:
            right = min(width_px, left + width_px)
            # 横向再切：单带内若仍超预算，横向对半切分并保留重叠。
            if (right - left) * (bottom - top) > params.max_pixels:
                half = (left + right) // 2
                boxes.append((left, top, half + overlap // 2, bottom))
                boxes.append((max(left, half - overlap // 2), top, right, bottom))
            else:
                boxes.append((left, top, right, bottom))
            left = right
            if left >= width_px:
                break
        if bottom >= height_px:
            break
        top = max(top + 1, bottom - overlap)
    # 去重叠区完全重复（极小图边界），保持顺序稳定。
    seen: set[tuple[int, int, int, int]] = set()
    unique: list[tuple[int, int, int, int]] = []
    for box in boxes:
        if box not in seen:
            seen.add(box)
            unique.append(box)
    return unique


def split_image_tiles(image: object, params: RenderParams) -> list[Tile]:
    """把 PIL 图像按像素预算切成带重叠的裁切块（坐标来自裁切框）。"""
    width, height = int(image.width), int(image.height)  # type: ignore[attr-defined]
    tiles: list[Tile] = []
    for idx, box in enumerate(tile_boxes(width, height, params), start=1):
        crop = image.crop(box)  # type: ignore[attr-defined]
        tiles.append(Tile(index=idx, box_px=box, image=crop))
    return tiles


def normalize_rotation(image: object, rotation_deg: int) -> object:
    """按 PDF 页旋转角规范方向（0/90/180/270），不改变像素值本身。"""
    angle = int(rotation_deg) % 360
    if angle == 0:
        return image
    if angle not in (90, 180, 270):
        raise ValueError(f"不支持的页旋转角: {rotation_deg!r}（仅 0/90/180/270）")
    from PIL import Image as _Image  # type: ignore

    transpose = {90: _Image.ROTATE_270, 180: _Image.ROTATE_180, 270: _Image.ROTATE_90}
    return image.transpose(transpose[angle])  # type: ignore[attr-defined]


def render_pdf_page_image(
    pdf_path: Path | str,
    page_no: int,
    *,
    dpi: int = 200,
) -> tuple[object, dict]:
    """用 pypdfium2 渲染单页（1 起），返回 (PIL 图像, 渲染元数据)。

    元数据含页旋转角、渲染尺寸与 dpi；坐标系即渲染像素坐标，后续裁切
    框与块坐标均由此派生。
    """
    if isinstance(page_no, bool) or not isinstance(page_no, int) or page_no < 1:
        raise ValueError("page_no 必须是从 1 起的整数")
    if dpi < 72 or dpi > 600:
        raise ValueError("dpi 超出支持范围 72..600")
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise BookOcrError(
            "book_page_unreadable",
            f"未安装 pypdfium2，无法渲染 PDF 页面（请安装 render extra）: {exc}",
        ) from exc
    try:
        from PIL import Image  # noqa: F401  # pypdfium2 to_pil 需要 Pillow
    except ImportError as exc:
        raise BookOcrError(
            "book_page_unreadable",
            f"未安装 Pillow，无法渲染 PDF 页面: {exc}",
        ) from exc
    target = Path(pdf_path)
    if not target.is_file():
        raise BookOcrError(
            "book_page_unreadable", f"PDF 文件不存在，无法渲染: {target}", {"path": str(target)}
        )
    try:
        document = pdfium.PdfDocument(str(target))
    except Exception as exc:  # noqa: BLE001
        raise BookOcrError(
            "book_page_unreadable",
            f"PDF 无法打开，无法渲染第 {page_no} 页（{type(exc).__name__}）",
            {"page": page_no},
        ) from exc
    try:
        if page_no > len(document):
            raise BookOcrError(
                "book_page_unreadable",
                f"PDF 页码越界: 第 {page_no} 页（共 {len(document)} 页）",
                {"page": page_no, "pages": len(document)},
            )
        page = document[page_no - 1]
        try:
            rotation = int(getattr(page, "rotation", 0) or 0)
        except Exception:  # noqa: BLE001 - 旋转不可得时按 0 记录，不编造
            rotation = 0
        scale = dpi / 72.0
        try:
            bitmap = page.render(scale=scale)
            image = bitmap.to_pil()
        except Exception as exc:  # noqa: BLE001
            raise BookOcrError(
                "book_page_unreadable",
                f"PDF 第 {page_no} 页渲染失败（{type(exc).__name__}）",
                {"page": page_no, "dpi": dpi},
            ) from exc
        meta = {
            "page": page_no,
            "dpi": dpi,
            "rotation": rotation,
            "width_px": int(image.width),
            "height_px": int(image.height),
        }
        return image, meta
    finally:
        document.close()


def image_to_png_bytes(image: object) -> bytes:
    """把 PIL 图像编码为 PNG 字节（发送给模型前统一 PNG）。"""
    import io

    buf = io.BytesIO()
    image.save(buf, format="PNG")  # type: ignore[attr-defined]
    return buf.getvalue()


def image_bytes_to_pil(data: bytes) -> object:
    """合成 PNG 字节 -> PIL 图像（测试夹具与外部页图入口）。"""
    import io

    from PIL import Image

    return Image.open(io.BytesIO(data)).copy()


# ---------------------------------------------------------------------------
# Ollama HTTP 客户端（传输可注入，便于 mock 测试）
# ---------------------------------------------------------------------------  # noqa: E501

# 传输签名：(method, path, json_body|None, timeout_s) -> (status, parsed)
Transport = Callable[[str, str, dict | None, float], tuple[int, object]]

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """拒绝一切重定向（R1.9）：回环 Ollama 无重定向需求，跟随 3xx
    会把含书页图像的请求外泄到重定向目标。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        raise urllib.error.URLError(f"拒绝跟随重定向: HTTP {code} -> {newurl}")


def _no_redirect_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirectHandler())


@dataclass(frozen=True)
class OllamaConfig:
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    connect_timeout: float = 5.0  # 探测（tags/show）连接超时（秒）
    read_timeout: float = 300.0  # 生成请求读超时（秒）
    prompt_version: str = PROMPT_VERSION
    api_style: str = "generate"  # generate | chat

    def __post_init__(self) -> None:
        if self.api_style not in ("generate", "chat"):
            raise ValueError("api_style 必须是 generate 或 chat")
        if self.connect_timeout <= 0 or self.read_timeout <= 0:
            raise ValueError("连接/读超时必须为正数（秒）")
        # R1.9：强制回环校验，含书页图像的请求禁止发往外部主机。
        from urllib.parse import urlparse

        host = urlparse(self.base_url).hostname or ""
        if host not in _LOOPBACK_HOSTS:
            raise ValueError(
                f"Ollama base_url 必须是本机回环地址（127.0.0.1/localhost/::1），拒绝外发: {self.base_url!r}"
            )

    def to_dict(self) -> dict:
        return {
            "base_url": self.base_url,
            "model": self.model,
            "connect_timeout": self.connect_timeout,
            "read_timeout": self.read_timeout,
            "prompt_version": self.prompt_version,
            "api_style": self.api_style,
        }


@dataclass
class ModelInfo:
    name: str
    digest: str | None = None
    size: int | None = None
    modified_at: str | None = None
    capabilities: list[str] = field(default_factory=list)
    template_sha256: str | None = None
    details: dict = field(default_factory=dict)

    @property
    def has_vision(self) -> bool:
        return "vision" in self.capabilities

    def summary(self) -> dict:
        """脱敏模型摘要（可安全写入公开报告：不含本机路径/模板原文）。"""
        return {
            "name": self.name,
            "digest_prefix": (self.digest or "")[:16] or None,
            "size": self.size,
            "modified_at": self.modified_at,
            "capabilities": list(self.capabilities),
            "has_vision": self.has_vision,
            "template_sha256": self.template_sha256,
            "family": self.details.get("family"),
            "parameter_size": self.details.get("parameter_size"),
        }


def _urllib_transport(base_url: str) -> Transport:
    """默认 urllib 传输：显式超时；不跟随重定向到外网（回环服务无重定向）。"""

    def _call(method: str, path: str, body: dict | None, timeout: float) -> tuple[int, object]:
        url = base_url.rstrip("/") + path
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with _no_redirect_opener().open(req, timeout=timeout) as resp:  # noqa: S310
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            # 保留状态码与截断错误体，供上层归类（不把响应体原文写入日志字段）。
            try:
                err_raw = exc.read().decode("utf-8", errors="replace")[:500]
            except Exception:  # noqa: BLE001
                err_raw = ""
            raise _HttpStatusError(exc.code, err_raw) from exc
        try:
            return 200, json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return 200, raw.decode("utf-8", errors="replace")

    return _call


class _HttpStatusError(RuntimeError):
    def __init__(self, status: int, body_snippet: str):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.body_snippet = body_snippet


class OllamaClient:
    """本机回环 Ollama 客户端：只探测与生成，不下载、不切换模型。"""

    def __init__(
        self,
        config: OllamaConfig | None = None,
        *,
        transport: Transport | None = None,
    ):
        self.config = config or OllamaConfig()
        self._transport = transport or _urllib_transport(self.config.base_url)

    # -- 探测 ---------------------------------------------------------------
    def list_models(self) -> list[dict]:
        """GET /api/tags；连接失败归类为 ocr_model_unavailable（不自动拉起服务）。"""
        try:
            status, payload = self._transport(
                "GET", "/api/tags", None, self.config.connect_timeout
            )
        except TimeoutError as exc:
            raise BookOcrError(
                "ocr_model_unavailable",
                f"Ollama 探测超时（{self.config.connect_timeout:.1f}s），服务可能未运行",
                {"base_url": self.config.base_url, "stage": "tags"},
            ) from exc
        except _HttpStatusError as exc:
            raise BookOcrError(
                "ocr_model_unavailable",
                f"Ollama /api/tags 返回 HTTP {exc.status}，无法探测模型",
                {"stage": "tags", "http_status": exc.status},
            ) from exc
        except Exception as exc:  # noqa: BLE001 - 连接类错误统一归类
            raise BookOcrError(
                "ocr_model_unavailable",
                f"Ollama 不可达（{type(exc).__name__}），请确认本机服务已运行",
                {"base_url": self.config.base_url, "stage": "tags"},
            ) from exc
        if status != 200 or not isinstance(payload, dict):
            raise BookOcrError(
                "ocr_model_unavailable",
                f"Ollama /api/tags 响应异常（HTTP {status}）",
                {"stage": "tags", "http_status": status},
            )
        models = payload.get("models")
        if not isinstance(models, list):
            raise BookOcrError(
                "ocr_model_unavailable",
                "Ollama /api/tags 响应缺少 models 列表",
                {"stage": "tags"},
            )
        return [m for m in models if isinstance(m, dict)]

    def probe_model(self) -> ModelInfo:
        """探测指定模型存在且具备 vision；缺失/无 vision → ocr_model_unavailable。"""
        models = self.list_models()
        hit = next((m for m in models if m.get("name") == self.config.model), None)
        if hit is None:
            raise BookOcrError(
                "ocr_model_unavailable",
                f"指定模型 {self.config.model!r} 在本机 Ollama 中不存在；"
                "本模块不自动下载或切换模型",
                {"model": self.config.model, "stage": "tags"},
            )
        capabilities = list(hit.get("capabilities") or [])
        # /api/tags 可能不回传 capabilities（旧版）；缺失时用 /api/show 补充并校验。
        show_caps: list[str] | None = None
        try:
            show = self.show_model()
        except BookOcrError:
            show = None
        if show is not None:
            show_caps = show.capabilities
            if not capabilities:
                capabilities = show_caps
        info = ModelInfo(
            name=str(hit.get("name")),
            digest=hit.get("digest"),
            template_sha256=show.template_sha256 if show is not None else None,
            size=hit.get("size"),
            modified_at=hit.get("modified_at"),
            capabilities=capabilities,
            details=dict(hit.get("details") or {}),
        )
        if show_caps and "vision" not in capabilities:
            info.capabilities = list(dict.fromkeys([*capabilities, *show_caps]))
        if not info.has_vision:
            raise BookOcrError(
                "ocr_model_unavailable",
                f"指定模型 {self.config.model!r} 不支持 vision（capabilities={info.capabilities}），"
                "无法执行图片识别；本模块不切换到其他模型",
                {"model": self.config.model, "capabilities": info.capabilities, "stage": "show"},
            )
        return info

    def show_model(self) -> ModelInfo:
        """POST /api/show 读取 capabilities 与模板摘要（不保存模板原文到公开报告）。"""
        body = {"name": self.config.model}
        try:
            status, payload = self._transport(
                "POST", "/api/show", body, self.config.connect_timeout
            )
        except TimeoutError as exc:
            raise BookOcrError(
                "ocr_model_unavailable",
                f"Ollama /api/show 超时（{self.config.connect_timeout:.1f}s）",
                {"stage": "show", "model": self.config.model},
            ) from exc
        except _HttpStatusError as exc:
            raise BookOcrError(
                "ocr_model_unavailable",
                f"Ollama /api/show 返回 HTTP {exc.status}，指定模型不可用",
                {"stage": "show", "model": self.config.model, "http_status": exc.status},
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise BookOcrError(
                "ocr_model_unavailable",
                f"Ollama /api/show 失败（{type(exc).__name__}）",
                {"stage": "show", "model": self.config.model},
            ) from exc
        if status != 200 or not isinstance(payload, dict):
            raise BookOcrError(
                "ocr_model_unavailable",
                f"Ollama /api/show 响应异常（HTTP {status}）",
                {"stage": "show", "model": self.config.model},
            )
        caps = payload.get("capabilities") or []
        template = payload.get("template") or ""
        tmpl_hash = (
            hashlib.sha256(str(template).encode("utf-8")).hexdigest() if template else None
        )
        return ModelInfo(
            name=self.config.model,
            capabilities=[str(c) for c in caps] if isinstance(caps, list) else [],
            template_sha256=tmpl_hash,
            details=dict(payload.get("details") or {}),
        )

    # -- 生成 ---------------------------------------------------------------
    def generate_image(
        self, image_bytes: bytes, prompt: str, task_type: str
    ) -> dict:
        """发送单图生成请求，返回 {text, elapsed_s, output_format, http_status}。

        超时 → ``ocr_timeout``；HTTP/连接失败 → ``ocr_request_failed``；
        响应形状非法 → ``ocr_response_invalid``。空文本不在此处假成功，
        由调用方按空响应处理（同样归类 ocr_response_invalid）。
        """
        if task_type not in TASK_TYPES:
            raise ValueError(f"未知 OCR 任务类型: {task_type!r}")
        if not image_bytes:
            raise BookOcrError(
                "ocr_response_invalid", "待识别图像为空，拒绝发送生成请求", {"task": task_type}
            )
        b64 = base64.b64encode(image_bytes).decode("ascii")
        if self.config.api_style == "chat":
            body: dict = {
                "model": self.config.model,
                "messages": [
                    {"role": "user", "content": prompt, "images": [b64]}
                ],
                "stream": False,
            }
            path = "/api/chat"
        else:
            body = {
                "model": self.config.model,
                "prompt": prompt,
                "images": [b64],
                "stream": False,
            }
            path = "/api/generate"
        started = time.monotonic()
        try:
            status, payload = self._transport("POST", path, body, self.config.read_timeout)
        except TimeoutError as exc:
            raise BookOcrError(
                "ocr_timeout",
                f"OCR 生成请求超时（读超时 {self.config.read_timeout:.1f}s，任务 {task_type}）",
                {"task": task_type, "stage": "generate", "http_status": None},
            ) from exc
        except _HttpStatusError as exc:
            raise BookOcrError(
                "ocr_request_failed",
                f"OCR 生成请求失败 HTTP {exc.status}（任务 {task_type}）",
                {"task": task_type, "stage": "generate", "http_status": exc.status},
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise BookOcrError(
                "ocr_request_failed",
                f"OCR 生成请求连接失败（{type(exc).__name__}，任务 {task_type}）",
                {"task": task_type, "stage": "generate"},
            ) from exc
        elapsed = time.monotonic() - started
        if status != 200:
            raise BookOcrError(
                "ocr_request_failed",
                f"OCR 生成请求返回 HTTP {status}（任务 {task_type}）",
                {"task": task_type, "stage": "generate", "http_status": status},
            )
        if self.config.api_style == "chat":
            msg = payload.get("message") if isinstance(payload, dict) else None
            text = str(msg.get("content") or "") if isinstance(msg, dict) else ""
        else:
            text = str(payload.get("response") or "") if isinstance(payload, dict) else ""
        if not isinstance(payload, dict):
            raise BookOcrError(
                "ocr_response_invalid",
                f"OCR 生成响应不是 JSON 对象（任务 {task_type}）",
                {"task": task_type, "stage": "generate"},
            )
        return {
            "text": text,
            "elapsed_s": elapsed,
            "output_format": detect_output_format(text),
            "http_status": status,
        }

    def release_model(self) -> dict:
        """请求卸载模型（keep_alive=0），分批加载间释放；失败不阻断已落盘结果。"""
        body = {"model": self.config.model, "keep_alive": 0}
        try:
            status, _payload = self._transport(
                "POST", "/api/generate", body, self.config.connect_timeout
            )
            return {"released": status == 200, "http_status": status}
        except Exception:  # noqa: BLE001 - 释放失败只记录，不覆盖已识别结果
            return {"released": False, "http_status": None}


def detect_output_format(text: str) -> str:
    """记录实际支持的输出格式：json | markdown_table | markdown | plain。"""
    stripped = (text or "").strip()
    if not stripped:
        return "empty"
    if stripped.startswith("{") or stripped.startswith("["):
        return "json"
    if "|" in stripped and "---" in stripped:
        return "markdown_table"
    if stripped.startswith("#") or "\n#" in stripped or stripped.startswith("- "):
        return "markdown"
    return "plain"


# ---------------------------------------------------------------------------
# 响应解析：页块、去重、续表连接、待核标记
# ---------------------------------------------------------------------------


def _norm_text(text: str) -> str:
    return " ".join((text or "").split()).strip()


def _needs_review(text: str) -> bool:
    """【待核】、□ 占位或不可辨认标注类别命中即待核（尺寸类禁止反推）。"""
    if "【待核】" in text or "□" in text:
        return True
    return any(hint in text for hint in _UNREADABLE_DIMENSION_HINTS)


def _parse_json_blocks(raw: str) -> list[dict] | None:
    """尝试解析模型 JSON 输出：{\"blocks\":[{kind,text,...}]} 或 [...]。"""
    stripped = raw.strip()
    if not (stripped.startswith("{") or stripped.startswith("[")):
        return None
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    items: list | None = None
    if isinstance(data, dict) and isinstance(data.get("blocks"), list):
        items = data["blocks"]
    elif isinstance(data, list):
        items = data
    if items is None:
        return None
    out: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "")
        kind = str(item.get("kind") or "paragraph")
        if kind not in ("paragraph", "heading", "list_item", "table_row", "caption", "formula", "cell"):
            kind = "paragraph"
        out.append(
            {
                "kind": kind,
                "text": text,
                "rowspan": item.get("rowspan"),
                "colspan": item.get("colspan"),
                "cells": item.get("cells"),
                "bbox_px": item.get("bbox_px"),
            }
        )
    return out


def parse_ocr_text(
    raw_text: str,
    task_type: str,
    *,
    tile: Tile | None = None,
    default_kind: str | None = None,
) -> list[dict]:
    """把模型原始文本解析为页块草稿（kind/text/坐标/标记），坐标来自裁切框。

    - 表格任务：Markdown ``|`` 行 → table_row（保留 cells 与脚注行）；
    - 图注任务：连续非空行 → caption；
    - 公式任务：含 ``$`` 的行 → formula，其余 → paragraph；
    - JSON 输出优先按块解析；模型未给置信度一律 ``confidence=None``。
    """
    if task_type not in TASK_TYPES:
        raise ValueError(f"未知 OCR 任务类型: {task_type!r}")
    kind_map = {
        "body": default_kind or "paragraph",
        "caption": "caption",
        "table": "table_row",
        "formula": "formula",
    }
    fallback_kind = kind_map[task_type]
    json_blocks = _parse_json_blocks(raw_text)
    drafts: list[dict] = []
    if json_blocks is not None:
        for item in json_blocks:
            text = item["text"]
            if not _norm_text(text) and item["kind"] != "table_row":
                continue
            drafts.append(
                {
                    "kind": item["kind"],
                    "text": text,
                    "cells": item.get("cells"),
                    "bbox_px": item.get("bbox_px"),
                    "rowspan": item.get("rowspan"),
                    "colspan": item.get("colspan"),
                    "confidence": None,
                }
            )
    else:
        for line in raw_text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if task_type == "table" and stripped.startswith("|"):
                cells = [c.strip() for c in stripped.strip("|").split("|")]
                text = " | ".join(cells)
                drafts.append({"kind": "table_row", "text": text, "cells": cells, "confidence": None})
                continue
            if task_type == "table" and ("---" in stripped):
                continue  # Markdown 分隔行不是数据行
            if task_type == "formula" and "$" in stripped:
                drafts.append({"kind": "formula", "text": stripped, "confidence": None})
                continue
            if stripped.startswith("#"):
                drafts.append({"kind": "heading", "text": stripped.lstrip("# ").strip(), "confidence": None})
                continue
            drafts.append({"kind": fallback_kind, "text": stripped, "confidence": None})
    # 表下脚注保留：表格任务中以“注”开头的非表格行标为脚注（不丢弃）。
    for d in drafts:
        if d["kind"] == "table_row" and d["text"].startswith(("注：", "注:", "备注")):
            d["is_footnote"] = True
    return drafts


def _page_box_px(tile: Tile, box: object) -> tuple[int, int, int, int] | None:
    """只接受明确的切片局部像素框。无效或缺少定位时保留原文。"""
    if not isinstance(box, (tuple, list)) or len(box) != 4 or any(type(v) is not int for v in box):
        return None
    left, top, right, bottom = box
    if not (0 <= left < right <= tile.width_px and 0 <= top < bottom <= tile.height_px):
        return None
    x, y = tile.box_px[:2]
    return left + x, top + y, right + x, bottom + y


def merge_tile_drafts(
    per_tile: list[tuple[Tile, list[dict]]],
) -> list[dict]:
    """跨切片只合并原图像素框、内容和结构一致的块，同片重复保留。"""
    merged: list[dict] = []
    seen: dict[tuple, int] = {}
    for tile, drafts in per_tile:
        # 同一框在同片出现多次时，跨片一对一匹配，不折叠同片的多个块。
        counts: dict[tuple, int] = {}
        for draft in drafts:
            box = _page_box_px(tile, draft.get("bbox_px"))
            if box is not None and draft["text"].strip():
                structure = [draft.get(k) for k in ("kind", "rowspan", "colspan", "cells", "is_footnote")]
                key = (box, draft["text"], json.dumps(structure, sort_keys=True))
                counts[key] = counts.get(key, 0) + 1
                if counts[key] <= seen.get(key, 0):
                    continue
                seen[key] = counts[key]
            entry = dict(draft)
            if box is not None:
                entry["page_bbox_px"] = list(box)
            entry["tile_index"] = tile.index
            entry["tile_box_px"] = list(tile.box_px)
            merged.append(entry)
    return merged


def _norm_header(cells: list[str] | None, text: str) -> tuple[str, ...]:
    if cells:
        return tuple(_norm_text(c) for c in cells)
    return tuple(_norm_text(p) for p in text.split("|"))


def link_cross_page_tables(
    prev_rows: list[dict],
    next_rows: list[dict],
    *,
    prev_units: list[str] | None = None,
    next_units: list[str] | None = None,
    context_match: bool = False,
) -> dict:
    """跨页续表连接判定：表头、单位、上下文三者匹配才连接。

    返回 {linked, reason, rows, footnotes}；未连接时两页表格分开保留，
    脚注与合并关系（rowspan/colspan）原样保留，不改写单元格内容。
    """
    def _first_header(rows: list[dict]) -> tuple[str, ...] | None:
        for r in rows:
            if r.get("kind") == "table_row" and not r.get("is_footnote"):
                return _norm_header(r.get("cells"), str(r.get("text") or ""))
        return None

    prev_h = _first_header(prev_rows)
    next_h = _first_header(next_rows)
    header_match = prev_h is not None and prev_h == next_h
    unit_match = (
        prev_units is not None
        and next_units is not None
        and [_norm_text(u) for u in prev_units] == [_norm_text(u) for u in next_units]
    )
    linked = bool(header_match and unit_match and context_match)
    footnotes = [
        r for r in [*prev_rows, *next_rows] if r.get("is_footnote")
    ]
    rows = [*prev_rows, *next_rows] if linked else list(next_rows)
    if linked:
        reason = "表头、单位与上下文匹配，按续表连接"
    elif not header_match:
        reason = "表头不匹配，不连接（两页表格分开保留）"
    elif not unit_match:
        reason = "单位行不匹配或缺单位行，不连接"
    else:
        reason = "上下文不匹配，不连接"
    return {
        "linked": linked,
        "reason": reason,
        "header_match": header_match,
        "unit_match": unit_match,
        "context_match": context_match,
        "rows": rows,
        "footnotes": footnotes,
    }


# ---------------------------------------------------------------------------
# 缓存与断点状态（临时文件校验后原子落盘）
# ---------------------------------------------------------------------------


def cache_key(
    *,
    file_sha256: str,
    page_no: int,
    region: str,
    render: RenderParams | dict,
    model: str,
    prompt_version: str,
    task_type: str,
    model_digest: str | None = None,
    template_sha256: str | None = None,
    rotation: int = 0,
    api_style: str = "generate",
    page_id: str | None = None,
    image_sha256: str | None = None,
) -> str:
    """缓存键：文件哈希/页号/区域/渲染参数/模型/提示版本/任务的稳定摘要。"""
    render_dict = render.to_dict() if isinstance(render, RenderParams) else dict(render)
    canon = {
        "v": CACHE_SCHEMA_VERSION,
        "file_sha256": str(file_sha256).lower(),
        "page_no": int(page_no),
        "region": str(region),
        "render": render_dict,
        "model": str(model),
        "model_digest": model_digest,
        "template_sha256": template_sha256,
        "rotation": rotation % 360,
        "api_style": api_style,
        "page_id": page_id,
        "image_sha256": image_sha256,
        "prompt_version": str(prompt_version),
        "task_type": str(task_type),
    }
    blob = json.dumps(canon, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def write_json_atomic(path: Path, payload: dict) -> Path:
    """校验后原子落盘：同目录临时文件写入+fsync+os.replace。

    磁盘不足等 OSError 原样抛出，由队列保存进度并暂停（不静默吞）。
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.tmp-{os.getpid()}")
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, target)
    return target


class CacheStore:
    """单页结果缓存目录：每页一个 {key}.json；损坏缓存显式报错不静默重跑。"""

    def __init__(self, cache_dir: Path | str):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def path_for(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def get(self, key: str) -> dict | None:
        """读取缓存；不存在返回 None；损坏/键不符 → ocr_resume_state_invalid。"""
        path = self.path_for(key)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BookOcrError(
                "ocr_resume_state_invalid",
                f"缓存文件损坏，拒绝静默覆盖（{path.name}）",
                {"cache_key": key, "category": "corrupt_cache"},
            ) from exc
        if not isinstance(data, dict) or data.get("cache_key") != key:
            raise BookOcrError(
                "ocr_resume_state_invalid",
                "缓存内容与键不匹配，拒绝使用",
                {"cache_key": key, "category": "corrupt_cache"},
            )
        if data.get("schema_version") != CACHE_SCHEMA_VERSION:
            raise BookOcrError(
                "ocr_resume_state_invalid",
                f"缓存版本不符: {data.get('schema_version')!r}",
                {"cache_key": key, "category": "corrupt_cache"},
            )
        status = data.get("status")
        if status not in PAGE_STATUSES:
            raise BookOcrError(
                "ocr_resume_state_invalid",
                f"缓存页状态未知: {status!r}",
                {"cache_key": key, "status": status, "category": "corrupt_cache"},
            )
        return data

    def put(self, key: str, payload: dict) -> Path:
        """校验页状态后原子写入；未知状态直接报错不写盘。"""
        _require_page_status(str(payload.get("status")))
        if payload.get("cache_key") != key:
            raise ValueError("缓存 payload.cache_key 与目标键不一致")
        if payload.get("schema_version") != CACHE_SCHEMA_VERSION:
            raise ValueError("缓存 payload.schema_version 不符")
        return write_json_atomic(self.path_for(key), payload)

    def total_bytes(self) -> int:
        total = 0
        for p in self.cache_dir.glob("*.json"):
            try:
                total += p.stat().st_size
            except OSError:
                continue
        return total


# ---------------------------------------------------------------------------
# 队列：单页串行、断点恢复、重试与隔离
# ---------------------------------------------------------------------------


@dataclass
class PageJob:
    """一页 OCR 任务（显式路径/页号/区域/参数）。

    ``image`` 为合成/PNG 入口（测试与外部页图）；``pdf_path``+``page_no``
    为真实 PDF 入口。两者二选一，页数/哈希由调用方显式提供（队列不猜路径）。
    """

    page_id_value: str
    page_no: int
    source_id: str
    file_sha256: str
    task_type: str = "body"
    region: str = "full"
    pdf_path: Path | str | None = None
    image: object | None = None  # PIL 图像（合成页或已渲染页）
    render: RenderParams | None = None
    rotation: int = 0
    skip: bool = False
    skip_reason: str = ""

    def resolved_render(self) -> RenderParams:
        if self.render is not None:
            return self.render
        return RenderParams(dpi=TASK_DEFAULT_DPI.get(self.task_type, 200))

    def cache_key_value(self, config: OllamaConfig, info: ModelInfo | None = None) -> str:
        return cache_key(
            file_sha256=self.file_sha256,
            page_no=self.page_no,
            region=self.region,
            render=self.resolved_render(),
            model=config.model,
            model_digest=info.digest if info else None,
            template_sha256=info.template_sha256 if info else None,
            rotation=self.rotation,
            api_style=config.api_style,
            page_id=self.page_id_value,
            image_sha256=hashlib.sha256(image_to_png_bytes(self.image)).hexdigest()
            if self.image is not None else None,
            prompt_version=config.prompt_version,
            task_type=self.task_type,
        )


def _verify_pdf_source(job: PageJob, verified: dict[Path, tuple]) -> None:
    """同一批次按当前文件身份复用摘要。每次续跑从空表重新校验。"""
    if job.pdf_path is None:
        return
    path = Path(job.pdf_path)
    try:
        stat = path.stat()
        signature = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, job.file_sha256)
        if verified.get(path) == signature:
            return
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError as exc:
        raise BookOcrError("book_page_unreadable", "源文件不可读，拒绝复用缓存",
                           {"category": "source_unavailable"}) from exc
    if digest != job.file_sha256.lower():
        raise BookOcrError("ocr_resume_state_invalid", "源文件与计划摘要不符，请重新建册",
                           {"category": "source_changed"})
    verified[path] = signature


def _process_memory_bytes() -> int | None:
    """读取当前进程 RSS：psutil 可用时读真实值，否则 None（报告注明不可得）。"""
    try:
        import psutil  # type: ignore

        return int(psutil.Process().memory_info().rss)
    except Exception:  # noqa: BLE001
        return None


def _percentile95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = 0.95 * (len(ordered) - 1)
    lo = int(rank)
    hi = min(lo + 1, len(ordered) - 1)
    frac = rank - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


class OcrQueue:
    """单页串行 OCR 队列：断点恢复不重复调用已通过页，失败隔离不阻断全批。"""

    def __init__(
        self,
        client: OllamaClient,
        *,
        cache_dir: Path | str,
        state_path: Path | str | None = None,
        max_retries: int = MAX_RETRIES,
        cancel_check: Callable[[], bool] | None = None,
    ):
        if max_retries < 0 or max_retries > 2:
            raise ValueError("重试次数必须在 0..2 之间（任务书上限 2 次）")
        self.client = client
        self.cache = CacheStore(cache_dir)
        self.state_path = Path(state_path) if state_path else self.cache.cache_dir / "state.json"
        self.max_retries = max_retries
        self._cancel_check = cancel_check or (lambda: False)
        # 模型调用计数（测试与报告核对断点恢复是否重复调用）。
        self.model_call_count = 0

    # -- 状态读写 ------------------------------------------------------------
    def _load_state(self) -> dict:
        if not self.state_path.is_file():
            return {"schema_version": STATE_SCHEMA_VERSION, "pages": {}}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BookOcrError(
                "ocr_resume_state_invalid",
                f"队列状态文件损坏，拒绝续跑以免重复调用（{self.state_path.name}）",
                {"category": "corrupt_state"},
            ) from exc
        if not isinstance(data, dict) or data.get("schema_version") != STATE_SCHEMA_VERSION:
            raise BookOcrError(
                "ocr_resume_state_invalid",
                "队列状态文件版本不符，拒绝续跑",
                {"category": "corrupt_state"},
            )
        if not isinstance(data.get("pages"), dict):
            raise BookOcrError(
                "ocr_resume_state_invalid",
                "队列状态 pages 结构损坏，拒绝续跑",
                {"category": "corrupt_state"},
            )
        return data

    def _save_state(self, state: dict) -> None:
        write_json_atomic(self.state_path, state)

    # -- 单页处理 ------------------------------------------------------------
    def _load_page_image(self, job: PageJob) -> tuple[object, dict]:
        if job.image is not None:
            image = normalize_rotation(job.image, job.rotation)
            meta = {
                "page": job.page_no,
                "dpi": job.resolved_render().dpi,
                "rotation": job.rotation,
                "width_px": int(image.width),  # type: ignore[attr-defined]
                "height_px": int(image.height),  # type: ignore[attr-defined]
            }
            return image, meta
        if job.pdf_path is None:
            raise BookOcrError(
                "book_page_unreadable",
                f"页任务缺少图像来源（pdf_path/image 均为空）: {job.page_id_value}",
                {"page_id": job.page_id_value},
            )
        image, meta = render_pdf_page_image(
            job.pdf_path, job.page_no, dpi=job.resolved_render().dpi
        )
        if int(meta.get("rotation") or 0) % 360 != 0 and job.rotation == 0:
            image = normalize_rotation(image, int(meta["rotation"]))
        elif job.rotation % 360 != 0:
            image = normalize_rotation(image, job.rotation)
        return image, meta

    def _run_page_once(self, job: PageJob, key: str, info: ModelInfo, verified: dict[Path, tuple]) -> dict:
        """单次尝试：渲染→分块→逐块生成→解析→落缓存。失败原样抛出归类。"""
        params = job.resolved_render()
        image, render_meta = self._load_page_image(job)
        _verify_pdf_source(job, verified)
        tiles = split_image_tiles(image, params)
        prompt = build_prompt(job.task_type, region_label=job.region)
        per_tile: list[tuple[Tile, list[dict]]] = []
        elapsed_tiles: list[float] = []
        output_formats: list[str] = []
        for tile in tiles:
            png = image_to_png_bytes(tile.image)
            self.model_call_count += 1
            result = self.client.generate_image(png, prompt, job.task_type)
            elapsed_tiles.append(float(result["elapsed_s"]))
            output_formats.append(str(result["output_format"]))
            raw = str(result["text"] or "")
            if not _norm_text(raw):
                raise BookOcrError(
                    "ocr_response_invalid",
                    f"模型返回空响应（页 {job.page_no}，块 {tile.index}，任务 {job.task_type}）",
                    {"page_id": job.page_id_value, "tile": tile.index, "category": "empty_response"},
                )
            per_tile.append((tile, parse_ocr_text(raw, job.task_type, tile=tile)))
        drafts = merge_tile_drafts(per_tile)
        if not drafts or all(not _norm_text(str(d.get("text") or "")) for d in drafts):
            raise BookOcrError(
                "ocr_response_invalid",
                f"模型响应无可定位文本（页 {job.page_no}，任务 {job.task_type}）",
                {"page_id": job.page_id_value, "category": "empty_response"},
            )
        source_id = job.source_id
        blocks: list[dict] = []
        needs_review = False
        for ordinal, draft in enumerate(drafts, start=1):
            text = str(draft.get("text") or "")
            if _needs_review(text):
                needs_review = True
            locator: dict = {
                "page": job.page_no,
                "ordinal": ordinal,
                "tile_box_px": draft.get("tile_box_px"),
                "rotation": render_meta.get("rotation"),
            }
            if draft.get("page_bbox_px") is not None:
                locator["page_bbox_px"] = draft["page_bbox_px"]
            block = {
                "block_id": contract_block_id(source_id, job.page_no, ordinal),
                "kind": draft.get("kind") or "paragraph",
                "text": text,
                "confidence": None,  # 模型未给置信度留空
                "locator": locator,
                "flags": (["needs_review"] if _needs_review(text) else [])
                + (["footnote"] if draft.get("is_footnote") else []),
            }
            for extra_key in ("cells", "rowspan", "colspan"):
                if draft.get(extra_key) is not None:
                    block[extra_key] = draft[extra_key]
            blocks.append(block)
        status = "review_required" if needs_review else "ocr_ok"
        payload = {
            "schema_version": CACHE_SCHEMA_VERSION,
            "contract_version": BOOK_CONTRACT_VERSION,
            "cache_key": key,
            "page_id": job.page_id_value,
            "source_id": source_id,
            "page_no": job.page_no,
            "file_sha256": job.file_sha256,
            "task_type": job.task_type,
            "region": job.region,
            "render": params.to_dict(),
            "render_meta": render_meta,
            "model": self.client.config.model,
            "model_digest": info.digest,
            "template_sha256": info.template_sha256,
            "rotation": job.rotation % 360,
            "api_style": self.client.config.api_style,
            "prompt_version": self.client.config.prompt_version,
            "status": status,
            "blocks": blocks,
            "elapsed_s": sum(elapsed_tiles),
            "tile_count": len(tiles),
            "output_formats": output_formats,
            "attempt": 0,  # 由队列回填实际尝试序号
        }
        self.cache.put(key, payload)
        return payload

    # -- 批处理 --------------------------------------------------------------
    def run(self, jobs: list[PageJob]) -> dict:
        """串行处理一页一页任务；返回含逐页结果与质量报告的 JSON 安全字典。

        断点语义：状态/缓存中已 ``ocr_ok``/``review_required`` 的页恢复时
        直接复用（零模型调用）；``failed`` 页在新一轮重新尝试（隔离的
        失败页不阻断后续页）；取消检查在每页开始前执行，取消则保存状态
        返回 ``paused``，剩余页保持 ``ocr_pending``。
        """
        state = self._load_state()
        started = time.monotonic()
        results: list[dict] = []
        failures_by_category: dict[str, int] = {}
        total_retries = 0
        paused = False
        state_save_error: str | None = None
        verified: dict[Path, tuple] = {}
        info = self.client.probe_model() if any(not job.skip for job in jobs) else None
        if info is not None and (not isinstance(info.digest, str) or not info.digest.strip()):
            raise BookOcrError("ocr_model_unavailable", "缺少模型摘要，无法校验缓存身份",
                               {"category": "model_digest_missing"})
        for job in jobs:
            key = job.cache_key_value(self.client.config, info)
            if paused:
                # 已因取消/磁盘不足暂停：剩余页只登记 pending，不再调用模型。
                state["pages"][job.page_id_value] = {
                    "page_id": job.page_id_value,
                    "status": "ocr_pending",
                    "cache_key": key,
                    "attempts": 0,
                    "error_code": None,
                }
                results.append(
                    {
                        "page_id": job.page_id_value,
                        "status": "ocr_pending",
                        "cache_key": key,
                        "attempts": 0,
                        "retries": 0,
                        "elapsed_s": None,
                        "resumed": False,
                        "error_code": None,
                    }
                )
                continue
            if self._cancel_check():
                paused = True
                # 取消后剩余页保持 pending（契约状态，不臆造已完成）。
                state["pages"][job.page_id_value] = {
                    "page_id": job.page_id_value,
                    "status": "ocr_pending",
                    "cache_key": key,
                    "attempts": 0,
                    "error_code": None,
                }
                results.append(
                    {
                        "page_id": job.page_id_value,
                        "status": "ocr_pending",
                        "cache_key": key,
                        "attempts": 0,
                        "retries": 0,
                        "elapsed_s": None,
                        "resumed": False,
                        "error_code": None,
                    }
                )
                continue
            if job.skip:
                entry = {
                    "page_id": job.page_id_value,
                    "status": "skipped",
                    "cache_key": key,
                    "attempts": 0,
                    "error_code": None,
                    "skip_reason": job.skip_reason or "显式跳过",
                }
                state["pages"][job.page_id_value] = entry
                results.append({**entry, "retries": 0, "elapsed_s": None, "resumed": False})
                continue
            cached: dict | None = None
            try:
                _verify_pdf_source(job, verified)
                cached = self.cache.get(key)
            except BookOcrError as exc:
                category = str(exc.details.get("category") or exc.code)
                failures_by_category[category] = failures_by_category.get(category, 0) + 1
                entry = {
                    "page_id": job.page_id_value,
                    "status": "failed",
                    "cache_key": key,
                    "attempts": 0,
                    "error_code": exc.code,
                    "category": category,
                }
                state["pages"][job.page_id_value] = entry
                results.append({**entry, "retries": 0, "elapsed_s": None, "resumed": False})
                continue
            prior = state["pages"].get(job.page_id_value) or {}
            # 缓存键已含文件/页/区域/渲染/模型/提示全部维度，命中已通过缓存
            # 即视为已完成（状态文件丢失也不重复调用）；键不符则自然未命中。
            if cached is not None and cached.get("status") in ("ocr_ok", "review_required"):
                entry = {
                    "page_id": job.page_id_value,
                    "status": cached["status"],
                    "cache_key": key,
                    "attempts": int(
                        prior.get("attempts") or cached.get("attempt") or 0
                    ),
                    "error_code": None,
                    "resumed": True,
                }
                results.append({**entry, "retries": 0, "elapsed_s": cached.get("elapsed_s")})
                continue
            attempts = 0
            last_error: BookOcrError | None = None
            last_category = "unknown"
            payload: dict | None = None
            while attempts <= self.max_retries:
                attempts += 1
                try:
                    assert info is not None
                    payload = self._run_page_once(job, key, info, verified)
                    break
                except BookOcrError as exc:
                    last_error = exc
                    last_category = str(exc.details.get("category") or exc.code)
                except OSError as exc:
                    # 磁盘不足等落盘失败：保存进度后暂停整批（不继续烧模型调用）。
                    category = "disk_full" if getattr(exc, "errno", None) in (28, 122) or "space" in str(exc).lower() else "io_error"
                    failures_by_category[category] = failures_by_category.get(category, 0) + 1
                    state["pages"][job.page_id_value] = {
                        "page_id": job.page_id_value,
                        "status": "ocr_pending",
                        "cache_key": key,
                        "attempts": attempts,
                        "error_code": "ocr_resume_state_invalid",
                        "category": category,
                    }
                    try:
                        self._save_state(state)
                    except OSError:
                        pass
                    results.append(
                        {
                            "page_id": job.page_id_value,
                            "status": "ocr_pending",
                            "cache_key": key,
                            "attempts": attempts,
                            "retries": max(0, attempts - 1),
                            "elapsed_s": None,
                            "resumed": False,
                            "error_code": "ocr_resume_state_invalid",
                            "category": category,
                        }
                    )
                    total_retries += max(0, attempts - 1)
                    paused = True
                    break
            if payload is not None:
                payload["attempt"] = attempts
                entry = {
                    "page_id": job.page_id_value,
                    "status": payload["status"],
                    "cache_key": key,
                    "attempts": attempts,
                    "error_code": None,
                }
                state["pages"][job.page_id_value] = entry
                results.append(
                    {
                        **entry,
                        "retries": attempts - 1,
                        "elapsed_s": payload.get("elapsed_s"),
                        "resumed": False,
                    }
                )
                total_retries += attempts - 1
            elif paused:
                continue
            else:
                code = last_error.code if last_error else "ocr_request_failed"
                failures_by_category[last_category] = failures_by_category.get(last_category, 0) + 1
                entry = {
                    "page_id": job.page_id_value,
                    "status": "failed",
                    "cache_key": key,
                    "attempts": attempts,
                    "error_code": code,
                    "category": last_category,
                }
                state["pages"][job.page_id_value] = entry
                results.append({**entry, "retries": attempts - 1, "elapsed_s": None, "resumed": False})
                total_retries += attempts - 1
        try:
            self._save_state(state)
        except OSError as exc:
            # 磁盘不足时状态可能写不下：报告显式记录，不假装已保存。
            state_save_error = f"{type(exc).__name__}: {exc}"
            paused = True
        report = self.quality_report(results, total_retries=total_retries, failures_by_category=failures_by_category)
        return {
            "schema_version": STATE_SCHEMA_VERSION,
            "contract_version": BOOK_CONTRACT_VERSION,
            "status": "paused" if paused else "completed",
            "pages": results,
            "model": self.client.config.model,
            "model_call_count": self.model_call_count,
            "elapsed_s": time.monotonic() - started,
            "state_save_error": state_save_error,
            "quality": report,
        }

    def quality_report(
        self,
        results: list[dict],
        *,
        total_retries: int,
        failures_by_category: dict[str, int],
    ) -> dict:
        """页耗时中位数/P95、峰值内存（可读时真实值，否则注明不可得）、失败分类。

        页状态计数经契约 ``page_status_counts`` 校验，未知状态报错。
        """
        statuses = [str(r.get("status")) for r in results]
        counts = page_status_counts(statuses)
        latencies = [
            float(r["elapsed_s"]) for r in results if r.get("elapsed_s") is not None
        ]
        memory = _process_memory_bytes()
        return {
            "page_count": len(results),
            "status_counts": counts,
            "latency_s": {
                "count": len(latencies),
                "median": statistics.median(latencies) if latencies else None,
                "p95": _percentile95(latencies),
            },
            "peak_memory_bytes": memory,
            "peak_memory_note": (
                "当前进程 RSS（psutil 实测）" if memory is not None else "不可得（未安装 psutil，不编造）"
            ),
            "failures_by_category": dict(failures_by_category),
            "total_retries": total_retries,
            "model_call_count": self.model_call_count,
            "cache_bytes": self.cache.total_bytes(),
        }

    def status_snapshot(self) -> dict:
        """读取已保存状态供 ``status`` 子命令展示（不触发模型调用）。"""
        state = self._load_state()
        pages = list(state["pages"].values())
        statuses = [str(p.get("status")) for p in pages]
        counts = page_status_counts(statuses) if pages else {name: 0 for name in PAGE_STATUSES}
        return {
            "schema_version": STATE_SCHEMA_VERSION,
            "contract_version": BOOK_CONTRACT_VERSION,
            "pages": pages,
            "status_counts": counts,
            "cache_bytes": self.cache.total_bytes(),
            "peak_memory_bytes": _process_memory_bytes(),
        }


def page_id_for_job(source_id: str, page_no: int) -> str:
    """便捷页 ID（与契约 page_id 同一规则）。"""
    return contract_page_id(source_id, page_no)


__all__ = [
    "CACHE_SCHEMA_VERSION",
    "DEFAULT_BASE_URL",
    "DEFAULT_MODEL",
    "MAX_RETRIES",
    "PROMPT_VERSION",
    "RENDERER_VERSION",
    "STATE_SCHEMA_VERSION",
    "TASK_DEFAULT_DPI",
    "TASK_TYPES",
    "BookOcrError",
    "CacheStore",
    "ModelInfo",
    "OcrQueue",
    "OllamaClient",
    "OllamaConfig",
    "PageJob",
    "RenderParams",
    "Tile",
    "build_prompt",
    "cache_key",
    "detect_output_format",
    "image_bytes_to_pil",
    "image_to_png_bytes",
    "link_cross_page_tables",
    "merge_tile_drafts",
    "normalize_rotation",
    "page_id_for_job",
    "parse_ocr_text",
    "render_pdf_page_image",
    "split_image_tiles",
    "tile_boxes",
    "write_json_atomic",
]
