"""S73 A 组实跑：施工参考清册 → 提取 → 验证 → Bundle → 编译。

本地离线运行（PowerShell 7，PYTHONUTF8=1）：

    uv run python scripts/cj_history_run.py --input-root D:\\tenderblueprint\\out\\私有资料库\\施工参考 --out D:\\tenderblueprint\\out\\仓颉蒸馏\\history

或直接（无项目依赖时）：

    uv run --no-project --with pyyaml --with jsonschema python scripts/cj_history_run.py ...

私有文本只在本机读取；标准输出仅匿名统计计数，不打印真实文件名、
正文或片段。断点：``PIPELINE_STATE.md`` 记录批次与已处理计数；
重复运行按 source_id + sha256 增量跳过未变更文件，只重算变更件。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tenderblueprint.distill.cj_history_bundle import (  # noqa: E402
    atomic_publish,
    build_bundle,
    destinations_json,
    render_glossary_md,
    render_needs_review_md,
    render_references_md,
    sha256_text,
    write_jsonl,
)
from tenderblueprint.distill.cj_history_extract import (  # noqa: E402
    extract_candidates,
    verify_candidate,
)
from tenderblueprint.distill.cj_history_inventory import (  # noqa: E402
    build_record,
    coverage_rows,
    enumerate_history_files,
    inventory_stats,
    mark_duplicates,
)

DEFAULT_INPUT = Path(r"D:\tenderblueprint\out\私有资料库\施工参考")
STATE_NAME = "PIPELINE_STATE.md"


def _load_state(out_root: Path) -> dict:
    state_path = out_root / STATE_NAME
    state: dict = {"processed": {}, "batches": []}
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {"processed": {}, "batches": []}
    state.setdefault("processed", {})
    state.setdefault("batches", [])
    return state


def _save_state(out_root: Path, state: dict) -> None:
    out_root.mkdir(parents=True, exist_ok=True)
    tmp = out_root / (STATE_NAME + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(out_root / STATE_NAME)


def run_batch(
    input_root: Path,
    out_root: Path,
    *,
    batch_size: int = 200,
    compile_bundle: bool = False,
    synthetic: bool = False,
) -> dict:
    """处理一批（或全部）：清册→提取→验证→Bundle 原子发布→可选编译。

    batch_size<=0 表示全部。返回脱敏统计（可安全回传的聚合计数）。
    """
    out_root = Path(out_root)
    staging = out_root.parent / (out_root.name + ".staging")
    state = _load_state(out_root)
    processed: dict = dict(state.get("processed") or {})

    files = enumerate_history_files(Path(input_root))
    if batch_size and batch_size > 0:
        files = files[:batch_size]

    records = []
    all_candidates = []
    verifications: dict = {}
    record_by_id: dict = {}
    changed = 0
    skipped = 0
    # 断点续跑：已发布批次的候选/验证从私有落盘恢复，未变更件不重算；
    # 恢复仅限本路私有输出目录，内容仍是同批已验证记录，不重复提炼。
    prior_candidates: dict[str, dict] = {}
    prior_rejected: list[dict] = []
    prev_cand_path = out_root / "candidates.jsonl"
    if prev_cand_path.is_file() and processed:
        try:
            for line in prev_cand_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                prior_candidates[row.get("candidate_id", "")] = row
        except (OSError, ValueError):
            prior_candidates = {}
    for path, rel in files:
        record = build_record(path, rel)
        records.append(record)
        record_by_id[record.source_id] = record
        prev = processed.get(record.source_id)
        if prev == record.sha256:
            skipped += 1
            # 从已发布 candidates.jsonl 恢复本源候选（避免整批重提炼时丢失）
            for row in prior_candidates.values():
                loc = row.get("locator") or {}
                if loc.get("source_id") == record.source_id:
                    from tenderblueprint.distill.cj_history_extract import Candidate as _Cand, Verification as _Ver
                    cand = _Cand(
                        candidate_id=row["candidate_id"],
                        extractor=row.get("extractor", "framework"),
                        title=row.get("title", ""),
                        source_id=record.source_id,
                        line_start=int(loc.get("line_start", 1)),
                        line_end=int(loc.get("line_end", loc.get("line_start", 1))),
                        requires=list(row.get("requires") or []),
                        excludes=list(row.get("excludes") or []),
                        variables=list(row.get("variables") or []),
                        summary=row.get("summary", ""),
                        task_topic=row.get("task_topic", ""),
                    )
                    all_candidates.append(cand)
                    verifications[cand.candidate_id] = verify_candidate(
                        cand, record, has_text_model=False)
            continue
        changed += 1
        text = Path(path).read_text(encoding="utf-8", errors="replace") \
            if record.status == "ok" else ""
        for cand in extract_candidates(text, record):
            all_candidates.append(cand)
            verifications[cand.candidate_id] = verify_candidate(cand, record, has_text_model=False)
        processed[record.source_id] = record.sha256

    dup_counts = mark_duplicates(records)
    stats = inventory_stats(records)
    result = build_bundle(
        records=records,
        candidates=all_candidates,
        verifications=verifications,
        record_by_id=record_by_id,
        synthetic=synthetic,
    )

    # ---- 落 staging 目录，验证后原子发布 ----
    if staging.exists():
        import shutil
        shutil.rmtree(staging)
    cap_dir = staging / ".cangjie" / "capabilities"
    (cap_dir / "cards").mkdir(parents=True, exist_ok=True)
    (cap_dir / "book").mkdir(parents=True, exist_ok=True)

    write_jsonl(staging / "sources.jsonl", [r.to_private_dict() for r in records])
    write_jsonl(staging / "coverage.jsonl", coverage_rows(records))

    cand_rows = [c.to_dict() for c in all_candidates]
    write_jsonl(staging / "candidates.jsonl", cand_rows)
    write_jsonl(staging / "rejected.jsonl",
                [{**r.get("candidate_id", {}), **r} if isinstance(r.get("candidate_id"), dict) else r
                 for r in result["rejected"]])
    (staging / "references.md").write_text(
        render_references_md(result["references"]), encoding="utf-8")
    (staging / "needs-review.md").write_text(
        render_needs_review_md(result["needs_review"]), encoding="utf-8")
    (staging / "GLOSSARY.md").write_text(
        render_glossary_md([c.task_topic for c in all_candidates]), encoding="utf-8")
    write_jsonl(staging / "evidence.jsonl", result["evidence"])

    overview_topics = sorted({c.task_topic for c in all_candidates})
    overview_body = (
        "# 施工参考（A 组）概览\n\n"
        f"- 输入文件：{stats['total']} 份；可用正文：{stats['by_status'].get('ok', 0)} 份；"
        f"纯图：{stats['by_status'].get('image_only', 0)} 份。\n"
        f"- 完全重复件：{stats['duplicate_files']} 份（只提炼规范件，出处保留）。\n"
        f"- 任务专题线索：{'、'.join(overview_topics) or '（无）'}。\n"
        "- 局限：名称/数值口径以原文件为准；本路只做结构与定位核查，"
        "语义改写待文本模型演练后复核；作者/年代无单一依据标未知。\n"
    )
    (staging / "BOOK_OVERVIEW.md").write_text(overview_body, encoding="utf-8")

    bundle = result["bundle"]
    if bundle is not None:
        try:
            import yaml  # 仓颉编译器同环境依赖；缺失时明确报错并指引用法
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "缺少 PyYAML：请用 uv run --no-project --with pyyaml 运行本脚本"
                "（或安装 pyyaml 后重试）"
            ) from exc
        (cap_dir / "verified.yaml").write_text(
            yaml.safe_dump(bundle, allow_unicode=True, sort_keys=False), encoding="utf-8")
        for slug, body in result["cards"].items():
            (cap_dir / "cards" / f"{slug}.md").write_text(body, encoding="utf-8")
        (cap_dir / "destinations.json").write_text(
            json.dumps(destinations_json(bundle["capabilities"]), ensure_ascii=False, indent=2),
            encoding="utf-8")
        (cap_dir / "book" / "glossary.md").write_text(
            render_glossary_md([c["title"] for c in bundle["capabilities"]]), encoding="utf-8")
        (cap_dir / "book" / "overview.md").write_text(overview_body, encoding="utf-8")
    else:
        (staging / "EMPTY_RESULT.md").write_text(
            "# 空结果\n\n本批无通过三重验证的结构类能力，不编造可用卡。"
            "详见 needs-review.md 与 rejected.jsonl。\n", encoding="utf-8")

    manifest = {
        "bundle_id": "bundle.cj-history",
        "source_pack": "history",
        "files_total": stats["total"],
        "files_available": stats["by_status"].get("ok", 0),
        "candidates": len(all_candidates),
        "verified_capabilities": result["verified_count"],
        "references": len(result["references"]),
        "needs_review": len(result["needs_review"]),
        "rejected": len(result["rejected"]),
        "duplicate_groups": sum(1 for v in dup_counts.values() if v > 1),
        "synthetic": synthetic,
    }
    if bundle is not None:
        manifest["capabilities"] = [
            {"capability_id": c["capability_id"], "slug": c["slug"]}
            for c in bundle["capabilities"]
        ]
    (staging / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    atomic_publish(staging, out_root)

    batch_no = len(state.get("batches") or []) + 1
    state["processed"] = processed
    state["batches"] = list(state.get("batches") or []) + [{
        "batch": batch_no,
        "processed": len(records),
        "changed": changed,
        "skipped_unchanged": skipped,
        "candidates": len(all_candidates),
        "verified": result["verified_count"],
    }]
    _save_state(out_root, state)

    compile_report: dict = {"compiled": False}
    if compile_bundle and bundle is not None:
        compile_report = _run_cangjie_compile(out_root, state)

    return {
        "stats": stats,
        "changed": changed,
        "skipped_unchanged": skipped,
        "result": {
            "candidates": len(all_candidates),
            "verified": result["verified_count"],
            "references": len(result["references"]),
            "needs_review": len(result["needs_review"]),
            "rejected": len(result["rejected"]),
        },
        "compile": compile_report,
        "synthetic": synthetic,
    }


def _run_cangjie_compile(out_root: Path, state: dict) -> dict:
    cj = Path.home() / ".codex" / "skills" / "cangjie-skill" / "scripts" / "cangjie.py"
    bundle_dir = out_root / ".cangjie" / "capabilities"
    out_dir = out_root.parent / "compiled-history"
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    cmd = [
        sys.executable, "-B", str(cj), "compile",
        "--bundle", str(bundle_dir),
        "--purpose", "workflow",
        "--output", "auto",
        "--yes",
        "--out", str(out_dir),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env, timeout=600)
    state.setdefault("compile", {})["last_exit"] = proc.returncode
    _save_state(out_root, state)
    return {
        "compiled": proc.returncode == 0,
        "exit_code": proc.returncode,
        "out": str(out_dir),
        "stderr_tail": (proc.stderr or "")[-500:],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S73 A 组仓颉蒸馏实跑")
    parser.add_argument("--input-root", default=str(DEFAULT_INPUT))
    parser.add_argument("--out", required=True, help="私有输出目录，如 D:\\tenderblueprint\\out\\仓颉蒸馏\\history")
    parser.add_argument("--batch-size", type=int, default=0, help="0=全部；>0 只处理前 N 份")
    parser.add_argument("--compile", action="store_true", help="Bundle 构建后调用仓颉原生编译")
    parser.add_argument("--synthetic", action="store_true", help="合成模式（案例标记合成，不读真实语料语义）")
    args = parser.parse_args(argv)

    report = run_batch(
        Path(args.input_root),
        Path(args.out),
        batch_size=args.batch_size,
        compile_bundle=args.compile,
        synthetic=args.synthetic,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
