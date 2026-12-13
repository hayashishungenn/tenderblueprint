#!/usr/bin/env python3
"""S45 检索评测脚本：对版本化索引运行查询并输出命中/误召回报告。

无标注查询文件（或无 relevant 字段）时只报运行结果，命中类指标为
``null`` 并注明未测，不伪造指标。``--strict`` 时有标注且未达目标
（前五命中率 < 90% 或禁用材料自动采纳 > 0）以退出码 1 结束。

示例（合成语料，离线、不联网）：
  uv run python scripts/retrieval_eval.py \
    --corpus tests/fixtures/s45/corpus.json \
    --queries tests/fixtures/s45/queries.json --strict
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tenderblueprint.distill.retrieval import (  # noqa: E402
    RetrievalError,
    RetrievalIndex,
    build_index,
    evaluate_index,
)


def _load_queries(path: str | None) -> list[dict]:
    if not path:
        return []
    doc = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if isinstance(doc, list):
        return [q for q in doc if isinstance(q, dict)]
    if isinstance(doc, dict) and isinstance(doc.get("queries"), list):
        return [q for q in doc["queries"] if isinstance(q, dict)]
    raise RetrievalError("queries_invalid", f"查询文件结构不支持: {path}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = argparse.ArgumentParser(prog="retrieval_eval", description="S45 历史原文检索评测（离线）")
    parser.add_argument("--index", default=None, help="已有索引版本目录（含 manifest.json）")
    parser.add_argument("--corpus", default=None, help="语料路径（目录/JSON/txt），与 --index 二选一；构建临时版本目录")
    parser.add_argument("--index-root", default=None, help="--corpus 构建时用的索引根目录（默认临时目录）")
    parser.add_argument("--queries", default=None, help="查询 JSON（列表或 {queries:[...]}）")
    parser.add_argument("--out", default=None, help="报告 JSON 写出路径（默认仅 stdout）")
    parser.add_argument("--limit", type=int, default=5, help="前 K 命中（默认 5）")
    parser.add_argument("--split", default=None, choices=("debug", "holdout", "all"), help="只评某留验切分")
    parser.add_argument("--strict", action="store_true", help="未达目标（有标注时）退出码 1")
    args = parser.parse_args(argv)
    if bool(args.index) == bool(args.corpus):
        parser.error("--index 与 --corpus 必须恰好提供一个")
    try:
        if args.index:
            index = RetrievalIndex(args.index)
            index_dir = str(Path(args.index).expanduser())
        else:
            root = args.index_root
            tmp_owned = None
            if not root:
                tmp_owned = tempfile.mkdtemp(prefix="s45-eval-index-")
                root = tmp_owned
            manifest = build_index(args.corpus, root)
            index_dir = str(manifest["index_dir"])
            index = RetrievalIndex(index_dir)
        queries = _load_queries(args.queries)
        if args.split and args.split != "all":
            queries = [q for q in queries if str(q.get("split") or q.get("family_split") or "") in (args.split, "")]
        report = evaluate_index(index, queries, limit=max(args.limit, 1))
        report["index_dir"] = index_dir
        report["index_version"] = index.index_version
        report["split_filter"] = args.split or "all"
        text = json.dumps(report, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8", newline="\n")
        print(text)
        if args.strict and report.get("annotated"):
            if report.get("target_met") is not True or (report.get("forbidden_adopted_count") or 0) > 0 \
                    or (report.get("nosolution_misadopted_count") or 0) > 0:
                return 1
        return 0
    except RetrievalError as exc:
        print(json.dumps({"error": exc.code, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": "eval_failed", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
