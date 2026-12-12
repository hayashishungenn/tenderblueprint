"""DOCX 结构提取（S22b）：标题树、段落、列表、表格、图题与图片关系。

只读解析标准 OOXML ``.docx``（python-docx 按 body 子元素顺序遍历，
保证段落与表格的文档顺序）。不渲染页面、不调用 Word；未渲染时
一律用段落号定位。输入按不可信数据处理：不执行宏/嵌入代码/外部
链接，文档内任何指令文字只作普通文本原样进入 ``text``。

目录与正文判定（任一命中即标 ``toc`` 并与正文分开计数）：
1. 样式名以 TOC 开头（``TOC 1``、``TOC Heading`` 等，大小写不敏感）；
2. 段落含 TOC 域指令（``w:instrText`` / ``w:fldSimple`` 中含 TOC）；
3. 标题文本恰为「目录」。
被标段落仍出现在 blocks 中（带 flag），但不进 heading_tree。

修订痕迹：段落/单元格 XML 含 ``w:ins`` / ``w:del`` 时标
``revision_pending``，提取文本只取现存 ``w:t``，不合并修订。
"""

from __future__ import annotations

import re
from pathlib import Path

from .blocks import make_block
from .sources import EXTRACTOR_VERSION, DistillError, resolve_or_validate_source

_CAPTION_RE = re.compile(r"^(图|表)\s*[0-9一二三四五六七八九十]+(?:[.\-—][0-9]+)*")
_HEADING_STYLE_RE = re.compile(r"^Heading (\d+)$")
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _has_revision(el) -> bool:
    return any(_local(node.tag) in ("ins", "del") for node in el.iter())


def _has_toc_field(el) -> bool:
    for node in el.iter():
        if _local(node.tag) == "instrText" and "TOC" in (node.text or "").upper():
            return True
        if _local(node.tag) == "fldSimple":
            instr = node.get(f"{{{_W}}}instr") or ""
            if "TOC" in instr.upper():
                return True
    return False


def _outline_level(p_el) -> int | None:
    # S22e P2-6：畸形 outlineLvl（如非数字）只降级为无级别，不崩整篇。
    for node in p_el.iter():
        if _local(node.tag) == "outlineLvl":
            val = node.get(f"{{{_W}}}val")
            if val is not None:
                try:
                    return int(val) + 1
                except (TypeError, ValueError):
                    return None
    return None


def _is_list_paragraph(paragraph, style_name: str) -> bool:
    if style_name.startswith("List"):
        return True
    ppr = paragraph._p.find(f"{{{_W}}}pPr")
    return ppr is not None and ppr.find(f"{{{_W}}}numPr") is not None


def _cell_text(tc) -> str:
    parts: list[str] = []
    for p_el in tc.iter():
        if _local(p_el.tag) == "p":
            text = "".join(
                node.text or ""
                for node in p_el.iter()
                if _local(node.tag) == "t"
            )
            parts.append(text)
    return "\n".join(p.strip() for p in parts if p.strip())


def _paragraph_images(paragraph) -> list[dict]:
    """收集段落内图片引用（r:embed），只记关系不读外部链接。"""
    images: list[dict] = []
    for node in paragraph._p.iter():
        if _local(node.tag) != "blip":
            continue
        rid = node.get(f"{{{_R}}}embed") or node.get(f"{{{_R}}}link")
        if rid:
            images.append({"rel_id": rid, "external": node.get(f"{{{_R}}}link") is not None})
    return images


def extract_docx(path: Path | str, root: Path | str | None = None, source: dict | None = None) -> dict:
    """提取 DOCX 结构，返回 {status, blocks, heading_tree, summary, source}。"""
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:  # pragma: no cover - 环境缺可选依赖
        raise DistillError(
            "backend_missing",
            f"缺少可选后端 python-docx，无法提取 DOCX 结构: {exc}；请安装 uv sync --all-extras",
        ) from exc

    target = Path(path)
    # S22e P2-7：source= 必须与目标路径/实际哈希一致，伪造记录抛 source_mismatch。
    record = resolve_or_validate_source(target, root=root, source=source)
    empty_summary = {
        "paragraphs": 0,
        "headings": 0,
        "toc_blocks": 0,
        "list_items": 0,
        "tables": 0,
        "table_rows": 0,
        "merged_cells": 0,
        "captions": 0,
        "images": 0,
        "missing_images": 0,
        "revision_pending_blocks": 0,
    }
    try:
        document = docx.Document(str(target))
    except Exception as exc:  # noqa: BLE001 - 损坏文件显式登记，不假成功
        return {
            "source_id": record["source_id"],
            "path": record["path"],
            "format": "docx",
            "extractor_version": EXTRACTOR_VERSION,
            "status": "unparseable",
            "error": f"DOCX 打开失败（{type(exc).__name__}）",
            "blocks": [],
            "heading_tree": [],
            "summary": empty_summary,
            "source": record,
        }

    # 第一遍：按 body 顺序收集条目与段落文本表（供图片前后段定位）。
    entries: list[dict] = []
    para_texts: dict[int, str] = {}
    para_idx = 0
    table_idx = -1
    for child in document.element.body.iterchildren():
        if _local(child.tag) == "p":
            para_idx += 1
            paragraph = Paragraph(child, document)
            para_texts[para_idx] = paragraph.text or ""
            entries.append({"type": "paragraph", "paragraph": paragraph, "index": para_idx})
        elif _local(child.tag) == "tbl":
            table_idx += 1
            entries.append({"type": "table", "table": Table(child, document), "index": table_idx})

    blocks: list[dict] = []
    heading_entries: list[dict] = []
    seq_img = 0
    for entry in entries:
        if entry["type"] == "paragraph":
            paragraph = entry["paragraph"]
            idx = entry["index"]
            text = para_texts[idx]
            style_name = paragraph.style.name if paragraph.style is not None else ""
            flags: list[str] = []
            if _has_revision(paragraph._p):
                flags.append("revision_pending")
            heading_match = _HEADING_STYLE_RE.match(style_name)
            level = int(heading_match.group(1)) if heading_match else _outline_level(paragraph._p)
            is_toc = (
                style_name.lower().startswith("toc")
                or _has_toc_field(paragraph._p)
                or (level is not None and text.strip() == "目录")
            )
            if is_toc:
                flags.append("toc")
            caption_match = (
                style_name == "Caption"
                or bool(_CAPTION_RE.match(text.strip()))
            ) and len(text.strip()) <= 200
            if level is not None and not _is_list_paragraph(paragraph, style_name):
                kind = "heading"
            elif caption_match and level is None:
                kind = "caption"
            elif _is_list_paragraph(paragraph, style_name):
                kind = "list_item"
            else:
                kind = "paragraph"
            if text.strip() or kind in ("heading", "caption"):
                extra: dict = {"style": style_name}
                if level is not None:
                    extra["heading_level"] = level
                block = make_block(
                    block_id=f"docx-p{idx:04d}",
                    locator={"paragraph": idx, "style": style_name},
                    kind=kind,
                    text=text,
                    flags=flags,
                    **extra,
                )
                blocks.append(block)
                if kind == "heading" and not is_toc:
                    heading_entries.append(
                        {
                            "level": level,
                            "text": text.strip(),
                            "paragraph": idx,
                            "style": style_name,
                            "block_id": block["block_id"],
                        }
                    )
            # 图片块紧随其所在段落，与前后段文本互链。
            for img in _paragraph_images(paragraph):
                seq_img += 1
                img_flags: list[str] = []
                part_name = None
                content_type = None
                blob_size = None
                if img["external"]:
                    img_flags.append("missing_image")
                else:
                    try:
                        part = document.part.rels[img["rel_id"]].target_part
                        part_name = str(part.partname)
                        content_type = part.content_type
                        blob_size = len(part.blob)
                    except Exception:  # noqa: BLE001 - 关系缺失即失联，不猜测
                        img_flags.append("missing_image")
                blocks.append(
                    make_block(
                        block_id=f"docx-img{seq_img:03d}-p{idx:04d}",
                        locator={"paragraph": idx, "rel_id": img["rel_id"]},
                        kind="image",
                        text="",
                        flags=img_flags,
                        part_name=part_name,
                        content_type=content_type,
                        blob_size=blob_size,
                        prev_paragraph_text=para_texts.get(idx - 1, ""),
                        next_paragraph_text=para_texts.get(idx + 1, ""),
                    )
                )
        else:
            table = entry["table"]
            t_idx = entry["index"]
            for r_idx, row in enumerate(table.rows):
                cells: list[dict] = []
                col = 0
                row_flags: list[str] = []
                for tc in row._tr.tc_lst:
                    tc_pr = tc.find(f"{{{_W}}}tcPr")
                    grid_span = 1
                    v_merge: str | None = None
                    if tc_pr is not None:
                        gs = tc_pr.find(f"{{{_W}}}gridSpan")
                        if gs is not None and gs.get(f"{{{_W}}}val"):
                            try:
                                grid_span = int(gs.get(f"{{{_W}}}val"))
                            except (TypeError, ValueError):
                                # S22e P2-6：畸形 gridSpan 降级为 1，不崩整篇。
                                grid_span = 1
                                row_flags.append("malformed_grid_span")
                        vm = tc_pr.find(f"{{{_W}}}vMerge")
                        if vm is not None:
                            v_merge = "restart" if vm.get(f"{{{_W}}}val") == "restart" else "continue"
                    covered = v_merge == "continue"
                    cell_text = "" if covered else _cell_text(tc)
                    if _has_revision(tc):
                        row_flags.append("revision_pending")
                    cells.append(
                        {
                            "col": col,
                            "text": cell_text,
                            "grid_span": grid_span,
                            "v_merge": v_merge,
                            "covered": covered,
                        }
                    )
                    col += grid_span
                blocks.append(
                    make_block(
                        block_id=f"docx-t{t_idx}-r{r_idx:03d}",
                        locator={"table": t_idx, "row": r_idx},
                        kind="table_row",
                        text=" | ".join(c["text"] for c in cells),
                        flags=sorted(set(row_flags)),
                        cells=cells,
                        column_count=col,
                    )
                )

    # 标题树：按级别栈构建嵌套；同级或回退时弹栈。
    tree: list[dict] = []
    stack: list[dict] = []
    for h in heading_entries:
        node = {**h, "children": []}
        while stack and stack[-1]["level"] >= h["level"]:
            stack.pop()
        if stack:
            stack[-1]["children"].append(node)
        else:
            tree.append(node)
        stack.append(node)

    summary = dict(empty_summary)
    summary["paragraphs"] = para_idx
    summary["tables"] = table_idx + 1
    for b in blocks:
        if b["kind"] == "heading":
            summary["headings"] += 1
        elif b["kind"] == "list_item":
            summary["list_items"] += 1
        elif b["kind"] == "caption":
            summary["captions"] += 1
        elif b["kind"] == "table_row":
            summary["table_rows"] += 1
            summary["merged_cells"] += sum(
                1
                for c in b.get("cells", [])
                if c.get("grid_span", 1) > 1 or c.get("v_merge") == "restart"
            )
        elif b["kind"] == "image":
            summary["images"] += 1
            if "missing_image" in b["flags"]:
                summary["missing_images"] += 1
        if "toc" in b["flags"]:
            summary["toc_blocks"] += 1
        if "revision_pending" in b["flags"]:
            summary["revision_pending_blocks"] += 1

    return {
        "source_id": record["source_id"],
        "path": record["path"],
        "format": "docx",
        "extractor_version": EXTRACTOR_VERSION,
        "status": "ok",
        "blocks": blocks,
        "heading_tree": tree,
        "summary": summary,
        "source": record,
        "notes": [
            "段落号为 body 顺序定位（未渲染，不含页码）",
            "目录条目以 toc flag 标记并排除于 heading_tree 之外",
            "修订痕迹只标记 revision_pending，不合并修订文本",
        ],
    }


__all__ = ["extract_docx"]
