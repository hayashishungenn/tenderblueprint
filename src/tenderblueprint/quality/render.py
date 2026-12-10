"""PDF 逐页渲染（可选 pypdfium2）。

用于视觉审核底图；不进行自动审美判断。缺依赖或渲染失败时显式报错。
每页记录源 PDF SHA-256，供导出门禁判断审核结论是否过期。
"""

from __future__ import annotations

import hashlib
from pathlib import Path


class RenderError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def render_pdf_pages(
    pdf_path: Path, out_dir: Path, scale: float = 1.5
) -> list[dict]:
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:  # pragma: no cover - 可选依赖
        raise RenderError(
            "render_dependency_missing", "未安装 pypdfium2，无法渲染 PDF 页面"
        ) from exc
    pdf_digest = file_sha256(pdf_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        document = pdfium.PdfDocument(str(pdf_path))
    except Exception as exc:
        raise RenderError("pdf_unreadable", f"PDF 无法打开: {exc}") from exc
    records = []
    try:
        for index in range(len(document)):
            page = document[index]
            try:
                bitmap = page.render(scale=scale)
                image = bitmap.to_pil()
                png = out_dir / f"page-{index + 1:04d}.png"
                image.save(png)
            except Exception as exc:
                raise RenderError(
                    "render_page_failed",
                    f"PDF 第 {index + 1} 页渲染失败: {exc}",
                    {"page": index + 1},
                ) from exc
            records.append(
                {
                    "page": index + 1,
                    "pdf_sha256": pdf_digest,
                    "png": str(png).replace("\\", "/"),
                    "width_px": image.width,
                    "height_px": image.height,
                    "sha256": hashlib.sha256(png.read_bytes()).hexdigest(),
                    "status": "pending",
                }
            )
    finally:
        document.close()
    return records
