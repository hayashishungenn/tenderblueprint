"""交付 PDF 身份信息排查（暗标合规的机器检查部分）。

检查范围：
- 页面文本、文档元数据、XMP、注释、书签、附件名称、公开文件名
- 默认从 data/persons.json 提取姓名与证书编号；可选 data/anonymity_terms.json
- 可选外部术语文件（CLI --terms）

明确限制：不识别 Logo、照片、扫描图内文字、图片水印、二维码内容与复杂矢量图形；
这些仍需逐页视觉审核。机器检查未命中不能证明暗标合规。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..workflow.state import atomic_write_json, utc_now

SEVERITIES = ("P0", "P1", "P2", "info")


class AnonymityError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _load_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as exc:
        raise AnonymityError(
            "anonymity_terms_invalid", f"术语文件解析失败: {path}: {exc}"
        ) from exc


def _add_term(
    terms: dict[str, dict], value: object, category: str, severity: str, source: str
) -> None:
    if not isinstance(value, str):
        return
    term = value.strip()
    if len(term) < 2:
        return
    existing = terms.get(term)
    if existing is None or SEVERITIES.index(severity) < SEVERITIES.index(
        existing["severity"]
    ):
        terms[term] = {
            "term": term,
            "category": category,
            "severity": severity,
            "source": source,
        }


def _terms_from_persons(root: Path) -> dict[str, dict]:
    terms: dict[str, dict] = {}
    data = _load_json(root / "data" / "persons.json")
    if data is None:
        return terms
    if not isinstance(data, list):
        raise AnonymityError(
            "anonymity_terms_invalid", "data/persons.json 必须是人员数组"
        )
    for person in data:
        if not isinstance(person, dict):
            continue
        _add_term(terms, person.get("name"), "person_name", "P0", "persons.json")
        for certificate in person.get("certificates") or []:
            if isinstance(certificate, dict):
                _add_term(
                    terms,
                    certificate.get("number"),
                    "certificate_number",
                    "P0",
                    "persons.json",
                )
        for item in person.get("performance") or []:
            if isinstance(item, dict):
                _add_term(
                    terms,
                    item.get("name"),
                    "past_project",
                    "P1",
                    "persons.json",
                )
    return terms


def _terms_from_file(terms: dict[str, dict], path: Path) -> None:
    data = _load_json(path)
    if isinstance(data, dict):
        data = data.get("terms")
    if not isinstance(data, list):
        raise AnonymityError(
            "anonymity_terms_invalid",
            f"术语文件必须是数组或包含 terms 数组的对象: {path}",
        )
    for item in data:
        if isinstance(item, str):
            _add_term(terms, item, "custom", "P1", str(path))
        elif isinstance(item, dict):
            severity = str(item.get("severity") or "P1")
            if severity not in SEVERITIES:
                raise AnonymityError(
                    "anonymity_terms_invalid", f"严重度无效: {severity}"
                )
            _add_term(
                terms,
                item.get("term"),
                str(item.get("category") or "custom"),
                severity,
                str(path),
            )


def load_terms(root: Path, extra_path: Path | None = None) -> dict[str, dict]:
    terms = _terms_from_persons(root)
    project_terms = root / "data" / "anonymity_terms.json"
    if project_terms.is_file():
        _terms_from_file(terms, project_terms)
    if extra_path is not None:
        _terms_from_file(terms, extra_path.expanduser().resolve())
    return terms


def _context(text: str, position: int, length: int, radius: int = 24) -> str:
    start = max(0, position - radius)
    end = min(len(text), position + length + radius)
    return re.sub(r"\s+", " ", text[start:end]).strip()


def _find_term(text: str, term: str) -> list[int]:
    folded = text.casefold()
    needle = term.casefold()
    positions = []
    start = 0
    while True:
        position = folded.find(needle, start)
        if position < 0:
            break
        positions.append(position)
        start = position + max(len(needle), 1)
    return positions


def _scan_text(
    text: str, terms: dict[str, dict], location: str, page: int | None
) -> list[dict]:
    hits = []
    compact = re.sub(r"\s+", "", text)
    for term, meta in terms.items():
        positions = _find_term(text, term)
        haystack = text
        if not positions and compact and compact != text:
            compact_term = re.sub(r"\s+", "", term)
            positions = _find_term(compact, compact_term)
            haystack = compact
            term_length = len(compact_term)
        else:
            term_length = len(term)
        for position in positions:
            hits.append(
                {
                    "location": location,
                    "page": page,
                    "term": term,
                    "category": meta["category"],
                    "severity": meta["severity"],
                    "context": _context(haystack, position, term_length),
                }
            )
    return hits


def _annotation_text(annotation) -> str:
    obj = annotation.get_object()
    values = []
    for key in ("/Contents", "/T", "/Subj", "/NM", "/RC"):
        value = obj.get(key)
        if value:
            values.append(str(value))
    return "\n".join(values)


def _outline_titles(items) -> list[str]:
    titles: list[str] = []
    if not isinstance(items, (list, tuple)):
        return titles

    def walk(entries) -> None:
        entries = list(entries)
        for position, item in enumerate(entries):
            if isinstance(item, (list, tuple)):
                walk(item)
                continue
            title = getattr(item, "title", None)
            if title:
                titles.append(str(title))
            # pypdf 7.x 的 reader.outline 已把子书签作为紧随父项的嵌套列表
            # 返回；此时以嵌套列表为准，不再同时展开 .children()，避免重复
            # 同一子树。仅当没有相邻嵌套列表时，才兼容可调用或可迭代的
            # children；真实读取异常继续向上抛出，由外层记 unknown 并阻断。
            if position + 1 < len(entries) and isinstance(
                entries[position + 1], (list, tuple)
            ):
                continue
            children = getattr(item, "children", None)
            if children is None:
                continue
            if callable(children):
                children = children()
            if children is None:
                continue
            if isinstance(children, (str, bytes)):
                raise TypeError("outline children 必须是书签项的可迭代集合")
            walk(list(children))

    walk(items)
    return titles


def _xobject_has_image(xobjects, depth: int = 0) -> bool:
    if depth > 8 or not xobjects:
        return False
    try:
        items = xobjects.get_object().items()
    except Exception:
        return False
    for _name, value in items:
        try:
            obj = value.get_object()
            subtype = str(obj.get("/Subtype") or "")
            if subtype == "/Image":
                return True
            if subtype == "/Form":
                form_resources = obj.get("/Resources")
                form_resources = (
                    form_resources.get_object() if form_resources else {}
                )
                nested = (
                    form_resources.get("/XObject")
                    if hasattr(form_resources, "get")
                    else None
                )
                if _xobject_has_image(nested, depth + 1):
                    return True
        except Exception:
            continue
    return False


def _extract_xmp_text(xmp) -> str:
    """提取 XMP 原始 XML 文本（R1.2）。

    首选 ``xmp.stream.get_data()`` 按 UTF-8（回退 latin-1）解码；
    其次序列化 ``xmp.rdf_root.toxml()``。皆失败返回空串，由调用方
    记 unknowns 阻断（xmp 对象存在但无法提取属 fail-closed）。
    """
    stream = getattr(xmp, "stream", None)
    if stream is not None:
        try:
            raw = stream.get_data()
        except Exception:
            raw = b""
        if raw:
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                try:
                    return raw.decode("latin-1")
                except Exception:  # noqa: BLE001
                    pass
    rdf_root = getattr(xmp, "rdf_root", None)
    if rdf_root is not None:
        try:
            text = rdf_root.toxml()
            if text:
                return str(text)
        except Exception:  # noqa: BLE001
            pass
    return ""


def inspect_pdf_anonymity(path: Path, terms: dict[str, dict]) -> dict:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise AnonymityError(
            "anonymity_dependency_missing", "未安装 pypdf，无法排查 PDF"
        ) from exc
    try:
        reader = PdfReader(str(path))
    except Exception as exc:
        raise AnonymityError("anonymity_pdf_unreadable", f"PDF 无法读取: {path}: {exc}") from exc

    hits: list[dict] = []
    unknowns: list[dict] = []
    image_pages: list[int] = []

    def unknown(location: str, kind: str, message: str, page: int | None = None) -> None:
        unknowns.append(
            {
                "location": location,
                "page": page,
                "kind": kind,
                "message": message,
            }
        )

    for index, page in enumerate(reader.pages, 1):
        try:
            text = page.extract_text() or ""
        except Exception as exc:
            text = ""
            unknown("页面文本", "text_extract_failed", str(exc), index)
        hits.extend(_scan_text(text, terms, "页面文本", index))
        try:
            annotations = page.get("/Annots") or []
            for annotation in annotations:
                content = _annotation_text(annotation)
                if content:
                    hits.extend(_scan_text(content, terms, "注释", index))
        except Exception as exc:
            unknown("注释", "annotation_scan_failed", str(exc), index)
        try:
            resources = page.get("/Resources")
            resources = resources.get_object() if resources else {}
            xobjects = resources.get("/XObject") if hasattr(resources, "get") else None
            if xobjects and _xobject_has_image(xobjects):
                image_pages.append(index)
                unknown(
                    "页面图片",
                    "image_unscanned",
                    "页面含图片对象，机器未识别图片内文字/水印，需逐页视觉审核",
                    index,
                )
        except Exception as exc:
            unknown("页面图片", "image_scan_failed", str(exc), index)

    metadata_texts = []
    try:
        metadata = reader.metadata or {}
        for key, value in metadata.items():
            if value:
                metadata_texts.append(f"{key}: {value}")
    except Exception as exc:
        unknown("元数据", "metadata_scan_failed", str(exc))
    try:
        xmp = getattr(reader, "xmp_metadata", None)
        if xmp is not None:
            # R1.2：str(xmp) 仅输出对象 repr，XMP XML 字段（dc:creator/
            # pdf:Producer 等）不在其中，写入的投标人信息会绕过暗标。
            # 优先取原始流字节解码，失败回退 rdf_root 序列化；两者皆
            # 失败但 xmp 对象存在时记 unknowns 阻断（fail-closed）。
            xmp_text = _extract_xmp_text(xmp)
            if xmp_text:
                metadata_texts.append(xmp_text)
            else:
                unknown("元数据", "xmp_extract_failed", "XMP 元数据存在但文本提取失败")
    except Exception as exc:
        unknown("元数据", "xmp_scan_failed", str(exc))
    hits.extend(_scan_text("\n".join(metadata_texts), terms, "元数据", None))

    outline = []
    try:
        outline = _outline_titles(reader.outline)
    except Exception as exc:
        unknown("书签", "outline_scan_failed", str(exc))
    hits.extend(_scan_text("\n".join(outline), terms, "书签", None))

    attachment_names = []
    try:
        attachments = reader.attachments or {}
        attachment_names = list(attachments.keys())
        for name, payloads in attachments.items():
            for payload in payloads or []:
                try:
                    decoded = bytes(payload).decode("utf-8-sig")
                except Exception:
                    unknown(
                        "附件内容",
                        "attachment_binary_unscanned",
                        f"附件 {name} 非 UTF-8 文本，未扫描内容",
                    )
                    continue
                hits.extend(_scan_text(decoded, terms, f"附件内容:{name}", None))
    except Exception as exc:
        unknown("附件名称", "attachment_scan_failed", str(exc))
    hits.extend(_scan_text("\n".join(attachment_names), terms, "附件名称", None))

    deduped = []
    seen = set()
    for hit in hits:
        key = (hit["location"], hit["page"], hit["term"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(hit)

    return {
        "file": str(path).replace("\\", "/"),
        "sha256": _sha256(path),
        "pages": len(reader.pages),
        "hits": deduped,
        "hit_count": len(deduped),
        "unknowns": unknowns,
        "complete": not unknowns,
        "image_pages": image_pages,
    }


def _sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def scan_anonymity(
    project_dir: Path,
    pdf_paths: list[Path] | None = None,
    terms_path: Path | None = None,
) -> dict:
    root = project_dir.expanduser().resolve()
    terms = load_terms(root, terms_path)
    if not terms:
        raise AnonymityError(
            "anonymity_terms_missing",
            "没有可排查的身份术语；请登记 data/persons.json 或 data/anonymity_terms.json",
        )
    if pdf_paths is None:
        pdf_paths = sorted((root / "deliverables" / "public").glob("*.pdf"))
    resolved = [path.expanduser().resolve() for path in pdf_paths]
    if not resolved:
        raise AnonymityError(
            "anonymity_pdf_missing", "没有待排查的公开 PDF"
        )
    files = [inspect_pdf_anonymity(path, terms) for path in resolved]
    for item in files:
        path = Path(item["file"])
        filename_hits = _scan_text(path.name, terms, "文件名", None)
        if filename_hits:
            item["hits"].extend(filename_hits)
            item["hit_count"] = len(item["hits"])
    summary = {
        "files": len(files),
        "terms": len(terms),
        "hits": sum(item["hit_count"] for item in files),
        "P0": sum(
            1
            for item in files
            for hit in item["hits"]
            if hit["severity"] == "P0"
        ),
        "P1": sum(
            1
            for item in files
            for hit in item["hits"]
            if hit["severity"] == "P1"
        ),
        "unknowns": sum(len(item.get("unknowns") or []) for item in files),
        "image_pages": sum(len(item.get("image_pages") or []) for item in files),
        "complete": all(item.get("complete", True) for item in files),
    }
    project_id = None
    state_data = _load_json(root / "project-state.json")
    if isinstance(state_data, dict):
        project_id = state_data.get("project_id")
    return {
        "generated_at": utc_now(),
        "project_id": project_id,
        "summary": summary,
        "terms": sorted(terms.values(), key=lambda item: item["term"]),
        "files": files,
        "limitations": [
            "不识别 Logo、照片、扫描图内文字、图片水印与二维码内容",
            "元数据/注释/书签/附件仅检查可读取的文本字段",
            "机器未命中不能证明暗标合规，必须结合逐页视觉审核",
        ],
    }


def write_anonymity_report(project_dir: Path, report: dict) -> Path:
    path = project_dir.expanduser().resolve() / "review" / "anonymity-report.json"
    atomic_write_json(path, report)
    return path
