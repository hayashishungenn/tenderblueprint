"""输入资料索引与文本层提取（Phase 2 第一步）。

支持：
- PDF 文本层逐页提取；扫描/混合/加密/损坏分别登记
- DOCX、PPTX、XLSX、DXF、TXT/MD/CSV 的可选解析
- 图片按二进制登记，不含 OCR
- 文件 SHA-256、类型、页数、文本字符数、来源 ID

明确限制：
- 不做 OCR；扫描件标记 scanned_or_no_text，不假装已读
- 不解析 DWG；要求提供 PDF/DXF
- 不提取复杂表格结构、图纸几何或评分规则
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

from .docx_style import extract_docx_style
from .legacy_office import LEGACY_OFFICE_MAP, convert_legacy_office
from .pptx_style import extract_pptx_style
from .ocr import (
    ocr_available,
    ocr_image,
    pdf_page_to_png,
    pdf_render_available,
    tesseract_version,
)
from ..workflow.state import (
    ProjectLock,
    atomic_write_json,
    load_state,
    save_state,
    utc_now,
)

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".csv"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
TYPE_BY_SUFFIX = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".pptx": "pptx",
    ".xlsx": "xlsx",
    ".csv": "csv",
    ".txt": "txt",
    ".md": "markdown",
    ".markdown": "markdown",
    ".dxf": "dxf",
    ".ifc": "ifc",
    ".dwg": "dwg",
    ".zip": "zip",
    **{s: "image" for s in IMAGE_SUFFIXES},
}


class IngestError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_id_for(relative_path: str) -> str:
    return "src-" + hashlib.sha256(relative_path.encode("utf-8")).hexdigest()[:12]


def detect_type(path: Path) -> str:
    suffix = path.suffix.lower()
    try:
        with path.open("rb") as fh:
            head = fh.read(8)
    except OSError:
        return "other"
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(path) as zf:
                names = zf.namelist()
        except zipfile.BadZipFile:
            return "other"
        if any(name.startswith("word/") for name in names):
            return "docx"
        if any(name.startswith("ppt/") for name in names):
            return "pptx"
        if any(name.startswith("xl/") for name in names):
            return "xlsx"
        # S60.3：非 OOXML 的普通 zip 登记为 zip（.zip 后缀或任意 zip 容器），
        # 供 --unpack-zip 安全解包；OOXML 已在上文按内容判别。
        if suffix == ".zip":
            return "zip"
        return "zip"
    if suffix == ".dwg":
        # S60.3：DWG 登记为自身类型，默认不支持解析（unsupported）；
        # --convert-dwg 时经 drawings 管线转换索引，许可门禁不变。
        return "dwg"
    if suffix == ".zip":
        # S60.3：普通 zip（非 OOXML 容器）登记为 zip 类型；
        # --unpack-zip 时安全解包后派生成员参与正常管线。
        return "zip"
    return TYPE_BY_SUFFIX.get(suffix, "other")


def _read_text_file(path: Path) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return path.read_text(encoding=encoding), encoding
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace"), "utf-8-replace"


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _index_text_path(path: Path, project_root: Path | None) -> str:
    """将页文本写盘路径转换为项目内规范相对路径（正斜杠）。"""
    if project_root is None:
        return str(path).replace("\\", "/")
    root = project_root.expanduser().resolve()
    try:
        return path.resolve().relative_to(root).as_posix()
    except (OSError, RuntimeError, ValueError) as exc:
        raise IngestError("unsafe_output_path", "文本索引路径越出项目目录") from exc


def _extract_pdf(
    path: Path,
    out_dir: Path,
    work_dir: Path,
    ocr: bool = False,
    ocr_lang: str = "chi_sim+eng",
    ocr_dpi: int = 200,
    ocr_backend: str = "auto",
    ocr_model: str | None = None,
    ocr_base_url: str | None = None,
    ocr_transport: object | None = None,
    project_root: Path | None = None,
) -> dict:
    result: dict = {
        "parser": "pypdf",
        "status": "unparsed",
        "page_count": None,
        "text_chars": 0,
        "pages": [],
        "notes": [],
    }
    try:
        from pypdf import PdfReader
    except ImportError:  # pragma: no cover - 核心依赖缺失
        result["status"] = "parser_missing"
        result["notes"].append("未安装 pypdf，无法读取 PDF")
        return result
    try:
        reader = PdfReader(str(path))
    except Exception as exc:
        result["status"] = "unparseable"
        result["notes"].append(f"PDF 打开失败: {exc}")
        return result
    if reader.is_encrypted:
        result["status"] = "encrypted"
        result["notes"].append("PDF 已加密，未尝试解密；请提供可读取版本")
        return result
    page_count = len(reader.pages)
    result["page_count"] = page_count
    total = 0
    for index, page in enumerate(reader.pages, 1):
        try:
            text = page.extract_text() or ""
        except Exception as exc:
            text = ""
            result["notes"].append(f"第 {index} 页文本提取失败: {exc}")
        chars = len(text.strip())
        total += chars
        entry = {"page": index, "chars": chars, "printed_page": None}
        if chars:
            rel = out_dir / f"p{index:04d}.txt"
            _write_text(rel, text)
            entry["text_path"] = _index_text_path(rel, project_root)
        result["pages"].append(entry)
    ocr_pages: list[int] = []
    if ocr and page_count:
        render_ok, render_reason = pdf_render_available()
        ok, reason = ocr_available(
            ocr_lang,
            backend=ocr_backend,
            base_url=ocr_base_url,
            model=ocr_model,
            transport=ocr_transport,  # type: ignore[arg-type]
        )
        if not render_ok or not ok:
            err = reason if not ok else render_reason
            result["ocr_error"] = err
            result["needs_human_review"] = True
            result["notes"].append(f"OCR 未执行: {err}")
        else:
            result["needs_human_review"] = True
            ocr_engines: list[str] = []
            for entry in result["pages"]:
                if entry["chars"] > 0:
                    continue
                prefix = work_dir / f"p{entry['page']:04d}"
                png, error = pdf_page_to_png(path, entry["page"], prefix, ocr_dpi)
                if error:
                    result["notes"].append(
                        f"第 {entry['page']} 页 OCR 渲染失败: {error}"
                    )
                    continue
                ocr_result = ocr_image(
                    png,
                    ocr_lang,
                    backend=ocr_backend,
                    base_url=ocr_base_url,
                    model=ocr_model,
                    transport=ocr_transport,  # type: ignore[arg-type]
                )
                if ocr_result.error:
                    result["notes"].append(
                        f"第 {entry['page']} 页 OCR 失败: {ocr_result.error}"
                    )
                    continue
                text = ocr_result.text.strip()
                if not text:
                    continue
                rel = out_dir / f"p{entry['page']:04d}.ocr.txt"
                _write_text(rel, text)
                entry["chars"] = len(text)
                entry["text_path"] = str(rel).replace("\\", "/")
                entry["ocr"] = True
                entry["needs_human_review"] = True
                entry["ocr_engine"] = ocr_result.engine
                ocr_pages.append(entry["page"])
                if ocr_result.engine not in ocr_engines:
                    ocr_engines.append(ocr_result.engine)
                total += len(text)
            if ocr_pages:
                # 索引汇总至少一次：ocr_engine 指向任一 OCR 页的完整引擎标识。
                result["ocr_pages"] = ocr_pages
                result["ocr_engine"] = ocr_engines[0]
                result["ocr_engines"] = ocr_engines
                result["parser"] = "pypdf+ocr"
                result["needs_human_review"] = True
                result["notes"].append("OCR 结果需人工复核（“needs_human_review=True”），不冒充原生文本层")

    result["text_chars"] = total
    if page_count == 0:
        result["status"] = "empty"
    elif total == 0:
        result["status"] = "scanned_or_no_text"
    elif ocr_pages:
        native = any(p["chars"] > 0 and not p.get("ocr") for p in result["pages"])
        if all(p["chars"] > 0 for p in result["pages"]):
            result["status"] = "mixed_ocr" if native else "ocr_text"
        else:
            result["status"] = "mixed_ocr"
    elif any(p["chars"] == 0 for p in result["pages"]):
        result["status"] = "mixed"
    else:
        result["status"] = "text_layer"
    return result


def _extract_docx(path: Path, out_dir: Path) -> dict:
    result = {"parser": "python-docx", "status": "unparsed", "text_chars": 0, "notes": []}
    try:
        import docx
    except ImportError:
        result["status"] = "parser_missing"
        result["notes"].append("未安装 python-docx")
        return result
    try:
        document = docx.Document(str(path))
    except Exception as exc:
        result["status"] = "unparseable"
        result["notes"].append(f"DOCX 打开失败: {exc}")
        return result
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                parts.append("\t".join(cells))
    text = "\n".join(parts)
    _write_text(out_dir / "document.txt", text)
    result["status"] = "text_layer"
    result["text_chars"] = len(text)
    result["paragraphs"] = len(document.paragraphs)
    result["tables"] = len(document.tables)
    style = extract_docx_style(path)
    if style.get("status") == "parsed":
        style_path = out_dir / "style.json"
        atomic_write_json(style_path, style)
        result["style_path"] = str(style_path).replace("\\", "/")
    return result


def _extract_pptx(path: Path, out_dir: Path) -> dict:
    result = {"parser": "python-pptx", "status": "unparsed", "text_chars": 0, "notes": []}
    try:
        from pptx import Presentation
    except ImportError:
        result["status"] = "parser_missing"
        result["notes"].append("未安装 python-pptx")
        return result
    try:
        prs = Presentation(str(path))
    except Exception as exc:
        result["status"] = "unparseable"
        result["notes"].append(f"PPTX 打开失败: {exc}")
        return result
    parts = []
    for index, slide in enumerate(prs.slides, 1):
        texts = []
        for shape in slide.shapes:
            if hasattr(shape, "text") and shape.text.strip():
                texts.append(shape.text.strip())
        if texts:
            parts.append(f"# slide {index}\n" + "\n".join(texts))
    text = "\n\n".join(parts)
    _write_text(out_dir / "slides.txt", text)
    result["status"] = "text_layer"
    result["text_chars"] = len(text)
    result["slide_count"] = len(prs.slides)
    style = extract_pptx_style(path)
    if style.get("status") == "parsed":
        style_path = out_dir / "style.json"
        atomic_write_json(style_path, style)
        result["style_path"] = str(style_path).replace("\\", "/")
    return result


def _extract_xlsx(path: Path, out_dir: Path) -> dict:
    result = {"parser": "openpyxl", "status": "unparsed", "text_chars": 0, "notes": []}
    try:
        import openpyxl
    except ImportError:
        result["status"] = "parser_missing"
        result["notes"].append("未安装 openpyxl")
        return result
    try:
        workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    except Exception as exc:
        result["status"] = "unparseable"
        result["notes"].append(f"XLSX 打开失败: {exc}")
        return result
    # R2.3.16：工作簿句柄 finally 关闭；text_chars 为字符数（非单元格数）。
    from contextlib import closing

    sheets = []
    total_chars = 0
    total_cells = 0
    try:
        with closing(workbook):
            for sheet in workbook.worksheets:
                rows = 0
                cells = 0
                chars = 0
                for row in sheet.iter_rows(values_only=True):
                    rows += 1
                    for value in row:
                        if value is None:
                            continue
                        cells += 1
                        chars += len(str(value))
                sheets.append({"name": sheet.title, "rows": rows, "cells": cells, "chars": chars})
                total_chars += chars
                total_cells += cells
    except Exception as exc:  # noqa: BLE001 - 遍历失败标 unparseable，不静默
        result["status"] = "unparseable"
        result["notes"].append(f"XLSX 遍历失败: {exc}")
        return result
    summary = {"sheets": sheets, "cells": total_cells, "chars": total_chars}
    atomic_write_json(out_dir / "workbook.json", summary)
    result["status"] = "text_layer"
    result["text_chars"] = total_chars
    result["sheet_count"] = len(sheets)
    result["sheets"] = sheets
    return result


def _extract_dxf(path: Path, out_dir: Path) -> dict:
    result = {"parser": "ezdxf", "status": "unparsed", "text_chars": 0, "notes": []}
    try:
        import ezdxf
    except ImportError:
        result["status"] = "parser_missing"
        result["notes"].append("未安装 ezdxf")
        return result
    try:
        doc = ezdxf.readfile(str(path))
        modelspace = doc.modelspace()
        entities = list(modelspace)
        layers = [layer.dxf.name for layer in doc.layers]
    except Exception as exc:
        result["status"] = "unparseable"
        result["notes"].append(f"DXF 读取失败: {exc}")
        return result
    summary = {
        "dxfversion": doc.dxfversion,
        "units": doc.header.get("$INSUNITS"),
        "entity_count": len(entities),
        "layers": layers,
        "entity_types": sorted({e.dxftype() for e in entities}),
    }
    atomic_write_json(out_dir / "drawing.json", summary)
    result["status"] = "parsed"
    result["text_chars"] = 0
    result["entity_count"] = len(entities)
    result["layers"] = layers
    return result


def _extract_text(path: Path, out_dir: Path) -> dict:
    text, encoding = _read_text_file(path)
    _write_text(out_dir / "source.txt", text)
    return {
        "parser": "text",
        "status": "text_layer",
        "text_chars": len(text),
        "encoding": encoding,
        "notes": [],
    }


def _extract_image(
    path: Path,
    out_dir: Path,
    ocr: bool = False,
    ocr_lang: str = "chi_sim+eng",
    ocr_backend: str = "auto",
    ocr_model: str | None = None,
    ocr_base_url: str | None = None,
    ocr_transport: object | None = None,
) -> dict:
    result = {
        "parser": "none",
        "status": "binary_only",
        "text_chars": 0,
        "notes": ["图片未 OCR；如含招标文字，需人工核对"],
    }
    if not ocr:
        return result
    ok, reason = ocr_available(
        ocr_lang,
        require_pdftoppm=False,
        backend=ocr_backend,
        base_url=ocr_base_url,
        model=ocr_model,
        transport=ocr_transport,  # type: ignore[arg-type]
    )
    if not ok:
        result["needs_human_review"] = True
        result["notes"].append(f"OCR 未执行: {reason}")
        result["ocr_error"] = reason
        return result
    ocr_result = ocr_image(
        path,
        ocr_lang,
        backend=ocr_backend,
        base_url=ocr_base_url,
        model=ocr_model,
        transport=ocr_transport,  # type: ignore[arg-type]
    )
    if ocr_result.error:
        result["needs_human_review"] = True
        result["notes"].append(f"OCR 失败: {ocr_result.error}")
        result["ocr_error"] = ocr_result.error
        return result
    text = ocr_result.text.strip()
    if not text:
        result["needs_human_review"] = True
        result["notes"].append("OCR 未识别出文字")
        return result
    rel = out_dir / "image.ocr.txt"
    _write_text(rel, text)
    eng = ocr_result.engine
    if eng == "tesseract":
        eng_display = tesseract_version() or "tesseract"
    else:
        eng_display = eng
    result.update(
        {
            "parser": "ocr",
            "status": "ocr_text",
            "text_chars": len(text),
            "text_path": str(rel).replace("\\", "/"),
            "ocr_engine": eng_display,
            "needs_human_review": True,
            "notes": ["OCR 结果需人工复核（“needs_human_review=True”），不冒充原生文本层"],
        }
    )
    return result


def _extract_other(path: Path) -> dict:
    return {
        "parser": "none",
        "status": "unsupported",
        "text_chars": 0,
        "notes": [
            f"暂不支持 {path.suffix or '未知'} 格式解析；PDF/DXF 等可读导出需由用户提供"
        ],
    }


def _extract_zip_member(path: Path) -> dict:
    """zip 派生成员不支持的类型登记（成员本身不递归解包）。"""
    return _extract_other(path)


def _extract_dwg_placeholder(path: Path, *, convert_dwg: bool = False) -> dict:
    """DWG 默认不支持解析；--convert-dwg 时由 drawings 管线转换索引。

    索引层只登记 unsupported 与转换提示，转换在 drawings 阶段完成；
    此处不静默假装已读，许可门禁在 dwg_adapter 内。
    """
    note = (
        "DWG 不直接解析；可用 ingest --drawings --convert-dwg "
        "经用户自备转换器（LibreDWG/ODA）转 DXF 后做几何索引"
        if convert_dwg
        else "DWG 不直接解析；如需几何索引可用 ingest --drawings --convert-dwg（需本机转换器）"
    )
    return {"parser": "none", "status": "unsupported", "text_chars": 0, "notes": [note]}


def _extract_zip_placeholder(path: Path, *, unpack_zip: bool = False) -> dict:
    """普通 zip 默认只登记盘点；--unpack-zip 时成员在索引后解包派生。"""
    note = (
        "ZIP 压缩包已登记；成员已安全解包至 analysis/unpacked/ 后派生登记"
        if unpack_zip
        else "ZIP 压缩包仅登记盘点；可用 ingest --unpack-zip 安全解包后参与解析"
    )
    return {"parser": "none", "status": "unsupported", "text_chars": 0, "notes": [note]}


def _extract_legacy_converted(
    path: Path, out_dir: Path, converted_dir: Path, root: Path
) -> dict:
    """用本机 LibreOffice 将旧版 Office 转为 OOXML 后复用现代提取器。

    转换成功时返回现代提取器结果并附加 ``converted_from`` /
    ``converted_path``（项目相对路径）/ ``converter``；转换失败或未装
    LibreOffice 时维持 ``unsupported`` 并记录具体原因。转换产物位于
    ``analysis/converted/``，源 ``input/`` 只读不改动。
    """
    result = convert_legacy_office(path, converted_dir)
    if result.path is None:
        extracted = _extract_other(path)
        extracted["notes"] = [
            f"旧版 Office 转换失败（{result.converter}）: {result.error}"
            "；可安装 LibreOffice 或改提供 .docx/.pptx/.xlsx 导出件"
        ]
        return extracted
    target_ext = LEGACY_OFFICE_MAP[path.suffix.lower()]
    extractors = {
        "docx": _extract_docx,
        "pptx": _extract_pptx,
        "xlsx": _extract_xlsx,
    }
    extracted = extractors[target_ext](result.path, out_dir)
    try:
        rel_converted = result.path.resolve().relative_to(root)
    except ValueError:
        rel_converted = result.path
    extracted["converted_from"] = path.suffix.lower()
    extracted["converted_path"] = Path(rel_converted).as_posix()
    extracted["converter"] = result.converter
    if result.cached:
        extracted.setdefault("notes", []).append("转换产物命中缓存（同 SHA-256 直接复用）")
    return extracted


def _load_sources(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    return data if isinstance(data, list) else []


def _invalidate_changed_evidence(path: Path, previous: dict[str, str]) -> None:
    """发布新来源前撤销旧版本的审核效力，保留旧版摘要、驳回意见与登记格式。"""
    if not previous or not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise IngestError("evidence_invalid", "证据登记不可读，已停止更新来源") from exc
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise IngestError("evidence_invalid", "证据登记格式错误，已停止更新来源")
    changed = False
    for item in items:
        sid = item.get("source_id")
        if sid not in previous:
            continue
        item.setdefault("source_sha256", previous[sid])
        if item.get("review_status") == "verified":
            item["review_status"] = "needs_check"
        changed = True
    if changed:
        atomic_write_json(path, data)


def index_inputs(
    project_dir: Path,
    ocr: bool = False,
    ocr_lang: str = "chi_sim+eng",
    ocr_dpi: int = 200,
    *,
    run_ocr: bool | None = None,
    ocr_backend: str = "auto",
    ocr_model: str | None = None,
    ocr_base_url: str | None = None,
    ocr_transport: object | None = None,
    convert_legacy: bool = False,
    unpack_zip: bool = False,
    convert_dwg: bool = False,
) -> dict:
    """索引 ``input/`` 并提取文本层。

    ``run_ocr`` 为新版别名（任务书签名），与旧 ``ocr`` 参数等价；二者任一为
    真才启用 OCR。``ocr_backend`` 支持 ``auto|paddle_ollama|tesseract``，
    ``ocr_transport`` 仅供离线单测注入（生产为 None，走回环客户端）。
    ``convert_legacy`` 为真时，旧版 ``.doc``/``.ppt``/``.xls`` 经本机
    LibreOffice 隔离转换到 ``analysis/converted/`` 后复用现代提取器；
    未装 LibreOffice 或转换失败时维持 ``unsupported`` 并记录原因。
    ``unpack_zip`` 为真时，普通 ``.zip`` 经安全解包到
    ``analysis/unpacked/`` 后派生成员登记参与正常管线（不递归嵌套）；
    ``convert_dwg`` 为真时 DWG 在索引层登记转换提示，实际转换与
    几何索引由 ``--drawings`` 管线完成（许可门禁在 dwg_adapter）。
    """
    root = project_dir.expanduser().resolve()
    with ProjectLock(root, purpose="ingest"):
        state = load_state(root)
        input_dir = root / "input"
        if not input_dir.is_dir():
            raise IngestError("input_missing", f"输入目录不存在: {input_dir}")
        sources_path = root / "data" / "sources.json"
        existing = {item.get("path"): item for item in _load_sources(sources_path)}
        state_inputs = {item.get("source_id"): item for item in state.get("inputs", [])}
        changed_sources: dict[str, str] = {}
        index_entries: list[dict] = []
        seen_paths: set[str] = set()
        by_type: dict[str, int] = {}
        by_status: dict[str, int] = {}
        total_chars = 0
        total_ocr_pages = 0
        total_ocr_items = 0
        ocr_engine: str | None = None
        unparseable: list[dict] = []

        # R2.3.16：input/ 链接边界收窄到 input_dir.resolve()——链接指向
        # 项目内其他目录（如 analysis/）同样拒绝，不只查项目根。
        input_resolved = input_dir.resolve()
        try:
            files = sorted(
                p
                for p in input_dir.rglob("*")
                if p.is_file() and not p.name.startswith(".")
            )
        except OSError as exc:
            raise IngestError("input_unreadable", f"输入目录遍历失败: {exc}") from exc
        for path in files:
            try:
                resolved = path.resolve()
                resolved.relative_to(input_resolved)
            except ValueError:
                raise IngestError("unsafe_input", f"输入文件越出输入目录: {path}")
            rel = path.relative_to(root).as_posix()
            seen_paths.add(rel)
            sid = source_id_for(rel)
            file_type = detect_type(path)
            digest = sha256_file(path)
            out_dir = root / "analysis" / "text" / sid
            work_dir = root / "build" / "ocr" / sid
            # R2.3.16：延迟遍历（docx/pptx/xlsx 内容迭代）纳入 try/except，
            # 失败返回 unparseable 登记，不中断整批索引。
            do_ocr = bool(ocr) or bool(run_ocr)
            try:
                if file_type == "pdf":
                    extracted = _extract_pdf(
                        path,
                        out_dir,
                        work_dir,
                        ocr=do_ocr,
                        ocr_lang=ocr_lang,
                        ocr_dpi=ocr_dpi,
                        ocr_backend=ocr_backend,
                        ocr_model=ocr_model,
                        ocr_base_url=ocr_base_url,
                        ocr_transport=ocr_transport,
                        project_root=root,
                    )
                elif file_type == "docx":
                    extracted = _extract_docx(path, out_dir)
                elif file_type == "pptx":
                    extracted = _extract_pptx(path, out_dir)
                elif file_type == "xlsx":
                    extracted = _extract_xlsx(path, out_dir)
                elif file_type == "dxf":
                    extracted = _extract_dxf(path, out_dir)
                elif file_type in ("txt", "markdown", "csv"):
                    extracted = _extract_text(path, out_dir)
                elif file_type == "image":
                    extracted = _extract_image(
                        path,
                        out_dir,
                        ocr=do_ocr,
                        ocr_lang=ocr_lang,
                        ocr_backend=ocr_backend,
                        ocr_model=ocr_model,
                        ocr_base_url=ocr_base_url,
                        ocr_transport=ocr_transport,
                    )
                elif (
                    convert_legacy
                    and file_type == "other"
                    and path.suffix.lower() in LEGACY_OFFICE_MAP
                ):
                    extracted = _extract_legacy_converted(
                        path, out_dir, root / "analysis" / "converted", root
                    )
                elif file_type == "dwg":
                    extracted = _extract_dwg_placeholder(path, convert_dwg=convert_dwg)
                elif file_type == "zip":
                    extracted = _extract_zip_placeholder(path, unpack_zip=unpack_zip)
                else:
                    extracted = _extract_other(path)
            except Exception as exc:  # noqa: BLE001 - 单文件失败隔离登记
                extracted = {
                    "status": "unparseable",
                    "parser": "unknown",
                    "text_chars": 0,
                    "notes": [f"解析失败: {exc}"],
                }

            source_status = (
                "registered"
                if extracted["status"] in ("text_layer", "parsed", "binary_only", "mixed", "scanned_or_no_text", "empty", "ocr_text", "mixed_ocr")
                else "unparseable"
            )
            record = {
                "source_id": sid,
                "path": rel,
                "type": file_type,
                "sha256": digest,
                "status": source_status,
                "extraction_method": extracted.get("parser"),
                "notes": "; ".join(extracted.get("notes", []))[:500],
            }
            if extracted.get("converted_from"):
                record["converted_from"] = extracted["converted_from"]
                record["converted_path"] = extracted.get("converted_path")
                record["converter"] = extracted.get("converter")
            if extracted.get("origin"):
                record["origin"] = extracted["origin"]
                record["parent_source_id"] = extracted.get("parent_source_id")
                record["parent_path"] = extracted.get("parent_path")
                record["archive_member"] = extracted.get("archive_member")
            if extracted.get("member_sha256"):
                record["member_sha256"] = extracted["member_sha256"]
            if isinstance(extracted.get("page_count"), int):
                record["page_count"] = extracted["page_count"]
            existing_item = existing.get(rel)
            old = existing_item if existing_item and existing_item.get("source_id") == sid else state_inputs.get(sid)
            if old and old.get("sha256") != digest:
                changed_sources[sid] = old.get("sha256") or ""
            if existing_item and existing_item.get("source_id") == sid:
                base = dict(existing_item)
                base.update(record)
                record = base
            existing[rel] = record
            state_inputs[sid] = {
                "source_id": sid,
                "path": rel,
                "sha256": digest,
                "type": file_type,
                "registered_at": utc_now(),
            }
            entry = {
                "source_id": sid,
                "path": rel,
                "type": file_type,
                "sha256": digest,
                "bytes": path.stat().st_size,
                "source_status": source_status,
                **extracted,
            }
            index_entries.append(entry)
            by_type[file_type] = by_type.get(file_type, 0) + 1
            by_status[extracted["status"]] = by_status.get(extracted["status"], 0) + 1
            total_chars += int(extracted.get("text_chars") or 0)
            page_ocr = len(extracted.get("ocr_pages") or [])
            image_ocr = 1 if file_type == "image" and extracted["status"] == "ocr_text" else 0
            total_ocr_pages += page_ocr
            total_ocr_items += page_ocr + image_ocr
            if extracted.get("ocr_engine"):
                ocr_engine = extracted["ocr_engine"]
            if extracted["status"] in ("unparseable", "parser_missing", "unsupported", "encrypted"):
                unparseable.append(
                    {
                        "path": rel,
                        "type": file_type,
                        "status": extracted["status"],
                        "notes": extracted.get("notes", []),
                    }
                )

        # S60.3 第二阶段：显式 --unpack-zip 时解包派生成员并正常管线登记。
        zip_report: dict | None = None
        if unpack_zip:
            from .archive import unpack_zip_archives

            zip_files = [
                p for p in files if detect_type(p) == "zip"
            ]
            if zip_files:
                zip_report = unpack_zip_archives(root, zip_files)
                # S63：父包必须按项目相对路径 + 内容哈希关联，禁止只按文件名
                # （A/图纸.zip 与 B/图纸.zip 同名异内容会串用）。先建
                # (相对路径, sha256) 与相对路径索引；archive 报告只带文件名
                # 与 sha256，据哈希精确命中。报告缺少逐包相对路径时用归属
                # 校验兜底：候选父包哈希须与报告 sha256 一致。
                parent_entries: list[dict] = []
                for entry in index_entries:
                    if str(entry.get("type") or "").lower() == "zip":
                        parent_entries.append(entry)
                parent_by_sha: dict[str, dict] = {}
                parent_by_rel: dict[str, dict] = {}
                for entry in parent_entries:
                    rel_norm = str(entry.get("path") or "").replace("\\", "/")
                    parent_by_rel[rel_norm] = entry
                    sha_norm = str(entry.get("sha256") or "").lower()
                    if sha_norm:
                        # 同哈希不同标段时保留多条候选，靠成员路径所属缓存
                        # 目录区分（缓存目录即父包 sha 前 16 位）。
                        parent_by_sha.setdefault(sha_norm, []).append(entry)  # type: ignore[arg-type]
                for archive_res in zip_report.get("archives", []):
                    parent_name = str(archive_res.get("archive") or "")
                    parent_sha = str(archive_res.get("sha256") or "").lower()
                    candidates = parent_by_sha.get(parent_sha) or []
                    cache_dir_name = str(archive_res.get("cache_dir") or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
                    parent_entry: dict = {}
                    for cand in candidates:
                        cand_cache = parent_sha[:16] if parent_sha else ""
                        if cache_dir_name and cand_cache and cache_dir_name == cand_cache:
                            # 同内容不同标段的两个父包缓存目录相同，无法靠
                            # 缓存区分归属——用成员写入顺序无法区分时保留
                            # 首个候选并标明来源关系按条目分别保留（下行）。
                            parent_entry = cand
                            break
                    if not parent_entry and candidates:
                        parent_entry = candidates[0]
                    if not parent_entry:
                        # 兜底：按文件名取唯一候选（罕见：报告 sha 缺失时）。
                        named = [
                            e for e in parent_entries
                            if Path(str(e.get("path") or "")).name == parent_name
                        ]
                        if len(named) == 1:
                            parent_entry = named[0]
                    parent_sid = str(parent_entry.get("source_id") or "")
                    parent_rel = str(parent_entry.get("path") or "")
                    parent_sha_bound = str(parent_entry.get("sha256") or parent_sha or "")
                    # 同哈希不同标段：成员缓存路径相同、source_id 相同，
                    # 必须按父包相对路径分别登记（见下 source_id 区分）。
                    same_hash_parents = [
                        e for e in parent_entries
                        if str(e.get("sha256") or "").lower() == parent_sha_bound and parent_sha_bound
                    ] if parent_sha_bound else []
                    for member in archive_res.get("unpacked", []):
                        member_path = Path(str(member.get("path") or ""))
                        if not member_path.is_file():
                            continue
                        try:
                            member_rel = member_path.resolve().relative_to(root).as_posix()
                        except ValueError:
                            continue
                        # S63：同内容不同标段共用缓存文件，但来源关系须分别
                        # 保留——逻辑成员键含父包相对路径；seen_paths 按
                        # 逻辑键判重，物理路径可重复登记（各标段一条）。
                        logical_key = f"{parent_rel}::{member_rel}" if parent_rel else member_rel
                        if logical_key in seen_paths:
                            continue
                        seen_paths.add(logical_key)
                        seen_paths.add(member_rel)
                        # source_id 按父包相对路径区分同缓存成员，避免跨
                        # 标段串用；无父包绑定时回退物理路径（旧登记兼容）。
                        if parent_rel and len(same_hash_parents) > 1:
                            msid = source_id_for(f"{parent_rel}!{member_rel}")
                        elif parent_rel:
                            msid = source_id_for(member_rel)
                        else:
                            msid = source_id_for(member_rel)
                        mtype = detect_type(member_path)
                        mdigest = sha256_file(member_path)
                        mout_dir = root / "analysis" / "text" / msid
                        mwork_dir = root / "build" / "ocr" / msid
                        try:
                            if mtype == "pdf":
                                mextracted = _extract_pdf(
                                    member_path, mout_dir, mwork_dir,
                                    ocr=do_ocr, ocr_lang=ocr_lang,
                                    ocr_backend=ocr_backend, ocr_model=ocr_model,
                                    ocr_base_url=ocr_base_url, ocr_transport=ocr_transport,
                                    project_root=root,
                                )
                            elif mtype == "docx":
                                mextracted = _extract_docx(member_path, mout_dir)
                            elif mtype == "pptx":
                                mextracted = _extract_pptx(member_path, mout_dir)
                            elif mtype == "xlsx":
                                mextracted = _extract_xlsx(member_path, mout_dir)
                            elif mtype == "dxf":
                                mextracted = _extract_dxf(member_path, mout_dir)
                            elif mtype in ("txt", "markdown", "csv"):
                                mextracted = _extract_text(member_path, mout_dir)
                            elif mtype == "image":
                                mextracted = _extract_image(
                                    member_path, mout_dir, ocr=do_ocr,
                                    ocr_lang=ocr_lang, ocr_backend=ocr_backend,
                                    ocr_model=ocr_model, ocr_base_url=ocr_base_url,
                                    ocr_transport=ocr_transport,
                                )
                            elif (
                                convert_legacy and mtype == "other"
                                and member_path.suffix.lower() in LEGACY_OFFICE_MAP
                            ):
                                mextracted = _extract_legacy_converted(
                                    member_path, mout_dir,
                                    root / "analysis" / "converted", root,
                                )
                            elif mtype == "dwg":
                                mextracted = _extract_dwg_placeholder(
                                    member_path, convert_dwg=convert_dwg
                                )
                            elif mtype == "zip":
                                mextracted = _extract_zip_member(member_path)
                            else:
                                mextracted = _extract_other(member_path)
                        except Exception as exc:  # noqa: BLE001 - 成员失败隔离
                            mextracted = {
                                "status": "unparseable", "parser": "unknown",
                                "text_chars": 0, "notes": [f"解析失败: {exc}"],
                            }
                        mextracted["origin"] = "unpacked_zip"
                        mextracted["parent_source_id"] = parent_sid
                        mextracted["parent_path"] = parent_rel
                        mextracted["parent_sha256"] = parent_sha_bound
                        mextracted["archive_member"] = str(member.get("member") or "")
                        try:
                            mextracted["member_sha256"] = sha256_file(member_path)
                        except OSError:
                            mextracted["member_sha256"] = mdigest
                        mstatus = (
                            "registered"
                            if mextracted["status"] in ("text_layer", "parsed", "binary_only", "mixed", "scanned_or_no_text", "empty", "ocr_text", "mixed_ocr")
                            else "unparseable"
                        )
                        mrecord = {
                            "source_id": msid,
                            "path": member_rel,
                            "type": mtype,
                            "sha256": mdigest,
                            "status": mstatus,
                            "extraction_method": mextracted.get("parser"),
                            "notes": "; ".join(mextracted.get("notes", []))[:500],
                            "origin": "unpacked_zip",
                            "parent_source_id": parent_sid,
                            "parent_path": parent_rel,
                            "parent_sha256": parent_sha_bound,
                            "archive_member": str(member.get("member") or ""),
                            "member_sha256": mextracted.get("member_sha256", ""),
                        }
                        if mextracted.get("converted_from"):
                            mrecord["converted_from"] = mextracted["converted_from"]
                            mrecord["converted_path"] = mextracted.get("converted_path")
                            mrecord["converter"] = mextracted.get("converter")
                        if isinstance(mextracted.get("page_count"), int):
                            mrecord["page_count"] = mextracted["page_count"]
                        existing_item = existing.get(member_rel)
                        if existing_item and existing_item.get("source_id") == msid:
                            base = dict(existing_item)
                            base.update(mrecord)
                            mrecord = base
                        existing[member_rel] = mrecord
                        state_inputs[msid] = {
                            "source_id": msid, "path": member_rel,
                            "sha256": mdigest, "type": mtype,
                            "registered_at": utc_now(),
                        }
                        mentry = {
                            "source_id": msid, "path": member_rel, "type": mtype,
                            "sha256": mdigest, "bytes": member_path.stat().st_size,
                            "source_status": mstatus, **mextracted,
                        }
                        index_entries.append(mentry)
                        by_type[mtype] = by_type.get(mtype, 0) + 1
                        by_status[mextracted["status"]] = by_status.get(mextracted["status"], 0) + 1
                        total_chars += int(mextracted.get("text_chars") or 0)
                        mpage_ocr = len(mextracted.get("ocr_pages") or [])
                        total_ocr_pages += mpage_ocr
                        total_ocr_items += mpage_ocr
                        if mextracted["status"] in ("unparseable", "parser_missing", "unsupported", "encrypted"):
                            unparseable.append(
                                {"path": member_rel, "type": mtype,
                                 "status": mextracted["status"],
                                 "notes": mextracted.get("notes", [])}
                            )

        # 已登记但本次不存在的源文件标记 missing
        # S63：派生来源必须绑定已发布且未变化的父包；缓存文件仍在不构成
        # 有效性。未启用解包、父包撤回/替换、成员变化或父包依据缺失时，
        # 派生置 missing 并提示重建，旧已核证据降为待复核（不自动恢复）。
        # 区分本次未启用解包（unpack_zip=False）与确实撤回（启用但父包
        # 不在本次解包集合/已缺失）：前者只标未启用，后者标父包失效。
        active_parent_keys: set[str] = set()
        if unpack_zip and zip_report is not None:
            for entry in index_entries:
                if str(entry.get("type") or "").lower() == "zip":
                    active_parent_keys.add(source_id_for(str(entry.get("path") or "")))
                    active_parent_keys.add(str(entry.get("path") or ""))
        for rel, item in list(existing.items()):
            is_derived = str(item.get("origin") or "") == "unpacked_zip"
            if is_derived:
                parent_sid = str(item.get("parent_source_id") or "")
                parent_path = str(item.get("parent_path") or "")
                parent_sha = str(item.get("parent_sha256") or "")
                if not unpack_zip:
                    # 本次未启用解包：派生不采信，标待启用（不算撤回静默丢失）。
                    item["status"] = "missing"
                    item.setdefault("notes", "")
                    item["notes"] = (
                        str(item.get("notes") or "")
                        + "; 本次未启用解包，派生来源不采信，请加 --unpack-zip 重建"
                    ).strip("; ")
                    if parent_sid:
                        changed_sources.setdefault(parent_sid, parent_sha)
                    continue
                # 已启用：父包须在本次登记中且哈希未变、成员仍在本次解包集。
                parent_ok = bool(parent_path) and (
                    parent_path in active_parent_keys or parent_sid in active_parent_keys
                )
                if parent_sha:
                    # 绑定哈希校验：当前父包登记哈希须与登记时一致。
                    current_parent = None
                    for cand in existing.values():
                        if str(cand.get("source_id") or "") == parent_sid and cand.get("type") == "zip":
                            current_parent = cand
                            break
                    if current_parent is None or str(current_parent.get("sha256") or "").lower() != parent_sha.lower():
                        parent_ok = False
                else:
                    # 旧登记缺父包依据：标记待重建，不自动采信。
                    parent_ok = False
                    item["notes"] = (
                        str(item.get("notes") or "")
                        + "; 派生登记缺少父包哈希依据，请重新解包重建"
                    ).strip("; ")
                if not parent_ok:
                    item["status"] = "missing"
                    item.setdefault("notes", "")
                    if "父包" not in str(item.get("notes") or ""):
                        item["notes"] = (
                            str(item.get("notes") or "")
                            + "; 父包已撤回或已变化，派生来源失效"
                        ).strip("; ")
                    if parent_sid:
                        changed_sources.setdefault(parent_sid, parent_sha)
                    continue
                # 父包有效但本成员未再解包（被撤回/改名）：以 seen 逻辑键判断。
                logical_key = f"{parent_path}::{rel}" if parent_path else rel
                if logical_key not in seen_paths and rel not in seen_paths:
                    item["status"] = "missing"
                    item.setdefault("notes", "")
                    item["notes"] = (
                        str(item.get("notes") or "")
                        + "; 解包成员已撤回或内容已变化，派生失效"
                    ).strip("; ")
                    changed_sources.setdefault(item.get("source_id") or "", str(item.get("sha256") or ""))
                continue
            if rel not in seen_paths:
                # 普通来源：按物理路径判缺（seen 含逻辑键与物理路径）。
                if rel in seen_paths:
                    continue
                item["status"] = "missing"
                item.setdefault("notes", "")
                item["notes"] = (str(item.get("notes") or "") + "; 输入文件未找到").strip("; ")

        sources = sorted(existing.values(), key=lambda x: x.get("path", ""))
        _invalidate_changed_evidence(root / "data" / "evidence.json", changed_sources)
        atomic_write_json(sources_path, sources)
        state["inputs"] = sorted(state_inputs.values(), key=lambda x: x.get("path", ""))
        now = utc_now()
        stage = state.setdefault("stages", {}).setdefault(
            "ingest",
            {"status": "not_started", "started_at": None, "finished_at": None, "artifacts": [], "errors": []},
        )
        stage["status"] = "completed"
        stage["started_at"] = stage.get("started_at") or now
        stage["finished_at"] = now
        stage["artifacts"] = [
            {"artifact_id": "source-index", "path": "analysis/index.json"},
            {"artifact_id": "source-registry", "path": "data/sources.json"},
        ]
        if state.get("status") == "draft":
            state["status"] = "in_progress"
        save_state(root, state)

        summary = {
            "generated_at": utc_now(),
            "project_id": state.get("project_id"),
            "files": len(index_entries),
            "by_type": by_type,
            "by_status": by_status,
            "total_text_chars": total_chars,
            "ocr_pages": total_ocr_pages,
            "ocr_items": total_ocr_items,
            "ocr_engine": ocr_engine,
            "unparseable": unparseable,
            "sources": index_entries,
            "zip_unpacked": (
                {
                    "archives": zip_report.get("summary", {}).get("archives", 0),
                    "unpacked_files": zip_report.get("summary", {}).get("unpacked_files", 0),
                    "blocked_entries": zip_report.get("summary", {}).get("blocked_entries", 0),
                }
                if zip_report is not None
                else None
            ),
        }
        atomic_write_json(root / "analysis" / "index.json", summary)
        return summary
