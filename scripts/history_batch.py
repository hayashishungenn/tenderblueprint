"""S66–S67 本机批处理入口：只读扫描 A 根、增量补提、断点续跑。

用法（本机私有，产物只写 %LOCALAPPDATA%\\TenderBlueprint\\s66-s72\\history\\）：
  uv run python scripts/history_batch.py --limit 200
  uv run python scripts/history_batch.py --max-seconds 120 --batch-id history-001
  uv run python scripts/history_batch.py --validate-only --batch-dir <批次目录>

仅本机脚本接触私有内容；标准输出仅脱敏统计，不回文件名/路径/正文。
低负载：单进程单写入者，--limit/--max-seconds 分段续跑，检查点跳过已完成件。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tenderblueprint.distill.history_batch import repair_checkpoint, run_batch  # noqa: E402
from tenderblueprint.distill.history_extract import validate_batch  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root-id", default="three-root-a", help="私有配置根 id（默认 three-root-a）")
    parser.add_argument("--config", default=None, help="私有配置路径（默认 reflib 配置；three-root-a 须指向 reference-library-three-roots.json）")
    parser.add_argument("--out-dir", default=None, help="私有输出根（默认 LOCALAPPDATA/TenderBlueprint/s66-s72/history）")
    parser.add_argument("--limit", type=int, default=None, help="最多处理件数（分段续跑用）")
    parser.add_argument("--max-seconds", type=float, default=None, help="时间预算秒数（到限发布当前批）")
    parser.add_argument("--batch-id", default=None, help="批次标识（默认自动生成）")
    parser.add_argument("--validate-only", action="store_true", help="仅校验已发布批次")
    parser.add_argument("--batch-dir", default=None, help="validate-only 时的批次目录")
    parser.add_argument("--repair-checkpoint", action="store_true", help="按已发布清单修复检查点（幂等，只读核对后移除未发布行）")
    args = parser.parse_args(argv)

    if args.repair_checkpoint:
        from tenderblueprint.distill.history_batch import default_private_out
        base = Path(args.out_dir) if args.out_dir else default_private_out()
        report = repair_checkpoint(base)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if args.validate_only:
        if not args.batch_dir:
            parser.error("--validate-only 须同时给 --batch-dir")
        report = validate_batch(Path(args.batch_dir))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    public = run_batch(
        root_id=args.root_id,
        config_path=args.config,
        out_dir=args.out_dir,
        limit=args.limit,
        max_seconds=args.max_seconds,
        batch_id=args.batch_id,
    )
    print(json.dumps(public, ensure_ascii=False, indent=2))
    return 0 if public["validate_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
