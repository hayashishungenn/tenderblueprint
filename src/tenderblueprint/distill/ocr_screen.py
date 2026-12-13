"""S33 的只读 OCR 调试集筛查。记录可疑现象，质量结论仍需人工对照。"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path

_INLINE_LOOP = re.compile(r"(.{1,40}?)\1{5,}")


def screen_lines(lines: list[str]) -> list[str]:
    """检测连续输出及大面积重复。忽略少量表头复现和短横线等分隔符。"""
    rows = [" ".join(line.split()) for line in lines if line.strip()]
    if not rows:
        return ["empty_output"]
    # 单行标题没有最小长度要求。重复块按占比和次数联合判断。
    if any(sum(1 for _ in run) >= 6 for _, run in groupby(rows)):
        return ["repeat_run"]
    if len(rows) >= 12 and len(set(rows)) < 0.7 * len(rows):
        if max(Counter(rows).values()) >= 6:
            return ["repeat_blocks"]
    for row in rows:
        for match in _INLINE_LOOP.finditer(row):
            if len(match[0]) >= 30 and any(ch.isalnum() for ch in match[1]):
                return ["repeat_inline"]
    return []


def _read(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("OCR 数据不是对象")
    return data


def _summarize(pages: list[dict]) -> dict:
    counts = Counter(code for page in pages for code in page["reasons"])
    return {
        "total": len(pages),
        "flagged": sum(bool(page["reasons"]) for page in pages),
        "reasons": dict(counts),
        "pages": pages,
    }


def _long(job: dict, matches: list[dict]) -> list[str]:
    if not matches:
        return ["missing_cache"]
    if len(matches) != 1:
        return ["ambiguous_cache"]
    page = matches[0]
    for field in ("source_id", "file_sha256", "page_no", "task_type"):
        if not job.get(field) or job[field] != page.get(field):
            return ["source_mismatch"]
    flags = [] if page.get("status") == "ocr_ok" else ["abnormal_status"]
    if page.get("done_reason") in {"length", "max_tokens"} or page.get("truncated"):
        flags.append("truncated")
    blocks = page.get("blocks")
    if not isinstance(blocks, list) or not all(
        isinstance(b, dict) and isinstance(b.get("text"), str) for b in blocks
    ):
        return flags + ["malformed_blocks"]
    return flags + screen_lines([line for b in blocks for line in b["text"].splitlines()])


def _short(path: Path, page_id: str) -> list[str]:
    if not path.is_file():
        return ["missing_comparison"]
    data = _read(path)
    if data.get("id") != page_id:
        return ["source_mismatch"]
    flags = []
    metrics = data.get("metric")
    reason = metrics[-1] if isinstance(metrics, list) and len(metrics) == 5 else None
    if reason in ("length", "max_tokens"):
        flags.append("truncated")
    elif reason != "stop":
        flags.append("abnormal_status")
    body = data.get("body")
    if not isinstance(body, str):
        return flags + ["malformed_body"]
    return flags + screen_lines(body.splitlines())


def screen_debug(ocr_dir: Path | str) -> dict:
    """对私有调试目录的两次实验分别计数，短提示未计划空白候选页。

    长提示缓存可能未记录生成停止原因，未检出截断不表示完整。
    短提示是未绑定文件散列的独立对照，严禁拿来替换缓存。
    """
    base = Path(ocr_dir)
    jobs = _read(base / "debug.json")["jobs"]
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("调试计划为空或非法")
    ids = [job["page_id"] for job in jobs]
    if len(ids) != len(set(ids)) or any(
        not re.fullmatch(r"[a-zA-Z0-9_.#-]+", key) for key in ids
    ):
        raise ValueError("无效或重复调试页 ID")
    cache = defaultdict(list)
    for file in (base / "cache").glob("*.json"):
        page = _read(file)
        if page.get("page_id") in ids:
            cache[page["page_id"]].append(page)
    long_pages, short_pages = [], []
    for job in jobs:
        key = job["page_id"]
        meta = {"page_id": key, "root_id": job["root_id"], "category": job["category"]}
        blank = job["category"].startswith("blank")
        reasons = _long(job, cache[key])
        if blank:
            reasons.append("blank_candidate")
        long_pages.append({**meta, "reasons": reasons})
        if not blank:
            flags = _short(base / f"compare-{key}.json", key)
            short_pages.append({**meta, "reasons": flags})
    return {
        "schema": "ocr-screen/1",
        "allow_auto_insert": False,
        "review_status": "pending",
        "long": _summarize(long_pages),
        "short": _summarize(short_pages),
    }
