#!/usr/bin/env python3
"""PoC PDF 结构检查：页数、尺寸、字体嵌入、中文文本、图片与表格表头重复。

用法: python examples/poc/verify_pdf.py examples/poc/out/document.pdf examples/poc/out/visual.pdf
仅用于 PoC 验证，不替代完整交付检查。
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pymupdf as fitz  # PyMuPDF 2.x 推荐导入方式
from pypdf import PdfReader

CJK = re.compile(r"[\u4e00-\u9fff]")


def inspect(path: Path, preview_dir: Path | None = None) -> dict:
    data = path.read_bytes()
    reader = PdfReader(str(path))
    doc = fitz.open(str(path))
    pages = []
    all_text = ""
    fonts: dict[str, dict] = {}
    for index, page in enumerate(doc):
        text = page.get_text("text")
        all_text += text
        info = {
            "page": index + 1,
            "width_pt": round(page.rect.width, 2),
            "height_pt": round(page.rect.height, 2),
            "text_chars": len(text),
            "cjk_chars": len(CJK.findall(text)),
            "images": len(page.get_images(full=True)),
            "seq_header": "序号" in text,
        }
        pages.append(info)
        for font in page.get_fonts(full=True):
            # (xref, ext, type, basefont, name, encoding, ...)
            key = font[3]
            fonts[key] = {
                "name": key,
                "ext": font[1],
                "type": font[2],
                "embedded": font[1] not in ("n/a", ""),
            }
        if preview_dir and index < 8:
            pix = page.get_pixmap(dpi=90)
            pix.save(preview_dir / f"{path.stem}-p{index + 1}.png")

    sizes = {(p["width_pt"], p["height_pt"]) for p in pages}
    report = {
        "path": str(path),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "pages": len(reader.pages),
        "page_sizes_pt": sorted(sizes),
        "uniform_page_size": len(sizes) == 1,
        "text_chars": len(all_text),
        "cjk_chars": len(CJK.findall(all_text)),
        "has_cjk_text": bool(CJK.search(all_text)),
        "fonts": sorted(fonts.values(), key=lambda f: f["name"]),
        "page_details": pages,
        "metadata": doc.metadata,
        "pdf_version": reader.pdf_header,
    }
    doc.close()
    return report


def main(argv: list[str]) -> int:
    if not argv:
        print("用法: verify_pdf.py <pdf> [<pdf> ...]", file=sys.stderr)
        return 2
    preview_dir = Path(argv[0]).parent
    preview_dir.mkdir(parents=True, exist_ok=True)
    reports = []
    for arg in argv:
        path = Path(arg)
        if not path.exists():
            print(json.dumps({"path": str(path), "error": "not_found"}, ensure_ascii=False))
            return 1
        reports.append(inspect(path, preview_dir))
    print(json.dumps(reports, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
