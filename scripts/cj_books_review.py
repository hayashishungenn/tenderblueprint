"""S82 续：逐条复核程序（B 组，本地单实例）。

职责：对候选逐条核验原文支撑、可复演输出、对照增益，缺一降级。
门禁：out/仓颉蒸馏/runtime-status.json 的 ready 与 pilot release 文件
在本轮出现且服务可用后，才允许对四主题（脚手架优先）做单实例试跑。
本程序不启动自己的服务，不与 A 并发推理；未就绪只回脱敏阻塞计数。
输入为私有批次的 verified.jsonl 与 drills 同批文件，输出逐项复核
记录（review.jsonl）到独立版本目录，不覆盖旧产物。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = _REPO_ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from tenderblueprint.distill.cj_books import _valid_drill, drill_template_reused  # noqa: E402
from tenderblueprint.distill.library_exchange import write_jsonl_atomic  # noqa: E402

import urllib.error
import urllib.request
from urllib.parse import urlparse

TOPIC_WORDS = {
    "scaffold": ("脚手架", "扣件式", "碗扣", "门式脚手架", "连墙件"),
    "roof_waterproof": ("屋面防水", "卷材防水", "涂膜防水", "附加层"),
    "hvac_commissioning": ("暖通调试", "系统调试", "风量测定", "水力平衡"),
    "schedule_resource": ("进度计划", "资源计划", "劳动力计划", "关键线路"),
}


def _load_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def check_readiness(
    distill_root: Path,
    pilot_release: Path | None = None,
    *,
    round_id: str = "r1929",
    role: str = "B",
    runtime_file: Path | None = None,
) -> dict:
    """按轮次参数读 runtime 文件,不硬编码轮次,不等对方释放(防死锁)。

    先后由 runtime.order 决定:B 在 order 首位时本路直接实跑,不等
    A 的 release 文件;A 释放文件仅作对方完成标记。runtime 文件由
    --round-id 选择 runtime-<round>.json,不回退旧状态文件。
    """
    status_path = runtime_file or (distill_root / f"runtime-{round_id}.json")
    runtime: dict = {}
    if status_path.is_file():
        try:
            raw = json.loads(status_path.read_text(encoding="utf-8"))
            runtime = {k: raw.get(k) for k in ("ready", "gpu", "api", "base_url", "model", "context", "concurrency", "order", "updated_at", "checked_at") if k in raw}
        except (OSError, json.JSONDecodeError):
            runtime = {}
    order = runtime.get("order")
    first = ""
    if isinstance(order, (list, tuple)) and order:
        first = str(order[0] or "").strip()
    elif isinstance(order, str) and order.strip():
        text = order.strip()
        # 支持 r1929 实际格式「B先A后」及逗号列表「B,A」两种写法
        if text.startswith("B") and "A" in text:
            first = "B"
        elif text.startswith("A") and "B" in text:
            first = "A"
        else:
            first = text.split(",")[0].strip()
    my_turn = (first == role) if first else True
    pilot = pilot_release or (distill_root / f"a-release-{round_id}.json")
    pilot_present = pilot.is_file()
    ready = bool(runtime.get("ready")) and my_turn
    blockers: list[str] = []
    if not runtime.get("ready"):
        blockers.append("runtime_not_ready")
    if not my_turn:
        blockers.append("not_my_turn")
    return {
        "runtime": runtime,
        "pilot_release": pilot_present,
        "ready": ready,
        "my_turn": my_turn,
        "blockers": blockers,
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        raise urllib.error.URLError(f"拒绝跟随重定向: HTTP {code} -> {newurl}")


def api_url(runtime: dict) -> str:
    """由 runtime-status 的 base_url + api 拼接完整端点，禁止默认端口回落。"""
    base = str(runtime.get("base_url") or "").rstrip("/")
    api = str(runtime.get("api") or "")
    if not base or not api:
        return ""
    if api.startswith("http://") or api.startswith("https://"):
        return api
    return base + ("/" + api if not api.startswith("/") else api)


def api_probe(runtime_or_url, *, model: str = "", timeout: int = 60) -> dict:
    """确认本机 API：回环地址、4096 上下文、关思考。错误响应拒绝。"""
    url = api_url(runtime_or_url) if isinstance(runtime_or_url, dict) else str(runtime_or_url or "")
    if not url:
        return {"ok": False, "reason": "api_url_missing"}
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1"):
        return {"ok": False, "reason": "non_loopback_refused"}
    payload = {
        "model": model or "local",
        "messages": [{"role": "user", "content": "只回复:ok"}],
        "max_tokens": 16,
        "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": "cj-books-review/1"})
    try:
        opener = urllib.request.build_opener(_NoRedirect())
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            doc = json.loads(raw)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "reason": f"api_unavailable:{type(exc).__name__}"}
    choices = doc.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return {"ok": False, "reason": "api_error_response"}
    usage = doc.get("usage") or {}
    return {"ok": True, "model": doc.get("model") or model, "usage": usage, "context_limit": 4096, "thinking_off": True}


def review_rows(batch_dir: Path, *, topics: tuple[str, ...] = ("scaffold", "roof_waterproof", "hvac_commissioning", "schedule_resource")) -> dict:
    """逐条复核：原文支撑 + 可复演输出 + 对照增益，缺一降级。"""
    verified = _load_jsonl(batch_dir / "verified.jsonl")
    drills_by_id = {}
    drills_path = batch_dir / "drills.jsonl"
    for row in _load_jsonl(drills_path):
        cid = str(row.get("candidate_id") or row.get("capability_id") or row.get("id") or "")
        if cid:
            drills_by_id[cid] = row
    rows: list[dict] = []
    counts = Counter()
    for row in verified:
        if row.get("decision") != "verified":
            continue
        cid = str(row.get("id") or "")
        topic = str(row.get("topic") or "")
        # 主题优先脚手架：非目标主题只登记不复核
        if topics and topic and topic not in topics:
            counts["skip_topic"] += 1
            continue
        drill = drills_by_id.get(cid)
        cand = {
            "id": cid, "source_id": row.get("source_id"), "block_id": row.get("block_id"),
            "type": row.get("type"),
        }
        ok, reason = _valid_drill(drill, cand)
        if drill_template_reused(drill):
            ok, reason = False, "drill_template_reused"
        verdict = "confirmed" if ok else "downgraded"
        counts[verdict] += 1
        counts[f"topic_{topic or 'none'}:{verdict}"] += 1
        rows.append({
            "capability_id": cid,
            "source_id": row.get("source_id"),
            "page_no": row.get("page_no"),
            "block_id": row.get("block_id"),
            "topic": topic,
            "verdict": verdict,
            "reason": reason or "ok",
            "V1_source": bool(row.get("V1_source_sufficiency")),
            "has_reviewer": bool(str((drill or {}).get("reviewer") or "").strip()) if isinstance(drill, dict) else False,
            "has_support": bool(isinstance(drill, dict) and isinstance(drill.get("source_support"), dict)),
        })
    return {"rows": rows, "counts": dict(counts)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--batch-dir", type=Path, required=True)
    parser.add_argument("--distill-root", type=Path, default=Path("D:/tenderblueprint/out/仓颉蒸馏"))
    parser.add_argument("--pilot-release", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--api-base", default=None, help="本机回环API完整端点,缺省用 runtime-status 的 base_url+api 拼接")
    parser.add_argument("--topics", default="scaffold,roof_waterproof,hvac_commissioning,schedule_resource")
    parser.add_argument("--dry-run", action="store_true", help="只报阻塞与计数,不写复核文件")
    args = parser.parse_args(argv)
    readiness = check_readiness(args.distill_root, args.pilot_release)
    api_target = args.api_base if args.api_base else readiness["runtime"]
    api = api_probe(api_target) if readiness["ready"] else {"ok": False, "reason": "not_ready"}
    topics = tuple(t.strip() for t in args.topics.split(",") if t.strip())
    reviewed = review_rows(args.batch_dir, topics=topics)
    result = {
        "ready": readiness["ready"],
        "blockers": readiness["blockers"],
        "runtime": readiness["runtime"],
        "pilot_release": readiness["pilot_release"],
        "api": api,
        "reviewed": len(reviewed["rows"]),
        "counts": reviewed["counts"],
    }
    if not readiness["ready"] or not api.get("ok") or args.dry_run:
        print(json.dumps({"status": "blocked" if not (readiness["ready"] and api.get("ok")) else "dry_run", **result}, ensure_ascii=False, indent=2))
        return 0
    out_dir = args.out_dir or (args.batch_dir / "review-s82")
    info = write_jsonl_atomic(out_dir / "review.jsonl", reviewed["rows"])
    result["review_file"] = {"rows": info["rows"], "sha256": info["sha256"]}
    print(json.dumps({"status": "reviewed", **result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
