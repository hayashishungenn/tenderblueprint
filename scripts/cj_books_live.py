"""r1929 四段分离实测驱动（B 组，本地单实例）：逐条保存可复演记录。

每条落盘 review-live-r1929/<capability_id>/ 下四段输入与原始响应、
校验哈希与验证结论；中断后按已完成条断点跳过，不重打已完成段。
不启服务、不并发；端点由 runtime 文件 base_url+api 拼接，关思考。
旧批次无原始响应的条目维持待核，须重新取证，禁止事后拼证。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.request
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = _REPO_ROOT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.cj_books_run import collect_held_isolated, collect_markdown_books, remap_pdf_page_ids  # noqa: E402
from scripts.cj_books_review import api_url  # noqa: E402
from tenderblueprint.distill.cj_books import extract_candidates, usable_blocks, verify_candidate  # noqa: E402

TOPIC_WORDS = {
    "scaffold": ("脚手架", "扣件式", "碗扣", "门式脚手架", "连墙件"),
    "roof_waterproof": ("屋面防水", "卷材防水", "涂膜防水", "附加层"),
    "hvac_commissioning": ("暖通调试", "系统调试", "风量测定", "水力平衡"),
    "schedule_resource": ("进度计划", "资源计划", "劳动力计划", "关键线路"),
    "full_queue": ("工程",),
}
STAGES = ("plan", "execution", "baseline", "judge")


def _hash16(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _atomic_write(path: Path, payload: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(payload, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def call_stage(endpoint: str, model: str, prompt: str) -> tuple[str, str]:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 800,
        "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(endpoint, data=data, headers={"Content-Type": "application/json", "User-Agent": "cj-books-live/1"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        raw = resp.read().decode("utf-8")
        doc = json.loads(raw)
    choices = doc.get("choices") or []
    if not choices:
        raise RuntimeError("api_error_response")
    text = str((choices[0].get("message") or {}).get("content") or "")
    return text, _hash16(text)


def parse_obj(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {}
    try:
        v = json.loads(m.group(0))
        return v if isinstance(v, dict) else {}
    except json.JSONDecodeError:
        return {}


def stage_prompts(cand: dict, frag: str, topic: str) -> dict[str, str]:
    task = f"{TOPIC_WORDS[topic][0]}类任务:结合原文列步骤与检查要点"
    return {
        "plan": (
            "你是规划员。只根据原文片段定标准,输出单个JSON对象,字段:"
            "input(新输入场景)、expected(预期输出)、points(预定必备要点数组,每项为原文短语)。"
            "不得产出实际答案。\n"
            f"任务:{task}\n原文片段(来源{cand['source_id']} 第{cand['page_no']}页):\n{frag}"
        ),
        "execution": (
            "你是执行者。只根据原文片段独立完成任务,输出单个JSON对象,字段:observed(实际输出)。\n"
            f"任务:{task}\n原文片段:\n{frag}"
        ),
        "baseline": (
            "你无任何原文。只凭任务描述独立列做法,输出单个JSON对象,字段:baseline(无能力对照要点)。\n"
            f"任务:{task}"
        ),
    }


def judge_prompt(plan: dict, execution: dict, baselined: dict) -> str:
    return (
        "你是独立评审员。比较预期与实际是否达成,输出单个JSON对象,字段:"
        "match(yes/no)、benefit(相对基线增益一句话)。\n"
        f"预期:{plan.get('expected','')}\n实际:{execution.get('observed','')}\n对照:{baselined.get('baseline','')}"
    )


class TurnLostError(RuntimeError):
    """owner/epoch 已轮转:本段须中止并保存断点,禁止越轮调用。"""


def assert_turn(turn_path: Path, *, owner: str, epoch: int) -> dict:
    """每段调用前核验 turn owner/epoch;不符即抛 TurnLostError。"""
    data = json.loads(turn_path.read_text(encoding="utf-8"))
    if str(data.get("owner") or "") != owner or int(data.get("epoch") or -1) != epoch:
        raise TurnLostError(f"turn owner={data.get('owner')} epoch={data.get('epoch')} expected {owner}/{epoch}")
    return data


def run_one(
    cand: dict,
    frag: str,
    topic: str,
    *,
    endpoint: str,
    model: str,
    item_dir: Path,
    force: bool = False,
    turn_path: Path | None = None,
    owner: str = "B",
    epoch: int = 1,
) -> dict:
    """单条四段实测：逐段断点保存、每段核验 owner/epoch，支持恢复。"""
    item_dir.mkdir(parents=True, exist_ok=True)
    done_path = item_dir / "verdict.json"
    if done_path.is_file() and not force:
        return json.loads(done_path.read_text(encoding="utf-8"))
    prompts = stage_prompts(cand, frag, topic)
    parsed: dict[str, dict] = {}
    hashes: dict[str, str] = {}
    texts: dict[str, str] = {}
    for stage in STAGES:
        if turn_path is not None:
            assert_turn(turn_path, owner=owner, epoch=epoch)
        prompt = prompts[stage] if stage != "judge" else judge_prompt(
            parsed.get("plan") or {}, parsed.get("execution") or {}, parsed.get("baseline") or {}
        )
        stage_dir = item_dir / stage
        req_path = stage_dir / "request.txt"
        resp_path = stage_dir / "response.txt"
        if req_path.is_file() and resp_path.is_file() and not force:
            resp_text = resp_path.read_text(encoding="utf-8")
            expected_hash = _hash16(resp_text)
            texts[stage] = resp_text
            hashes[stage] = expected_hash
            parsed[stage] = parse_obj(resp_text)
            continue
        _atomic_write(req_path, prompt)
        resp_text, resp_hash = call_stage(endpoint, model, prompt)
        _atomic_write(resp_path, resp_text)
        texts[stage] = resp_text
        hashes[stage] = resp_hash
        parsed[stage] = parse_obj(resp_text)
    plan, execution, baselined, judge = (
        parsed.get("plan") or {}, parsed.get("execution") or {},
        parsed.get("baseline") or {}, parsed.get("judge") or {},
    )
    actors = {"plan": "planner", "execution": "executor", "baseline": "baseline", "judge": "judge"}
    drill = {
        "candidate_id": cand["id"],
        "input": str(plan.get("input") or ""),
        "expected": str(plan.get("expected") or ""),
        "observed": str(execution.get("observed") or ""),
        "benefit": str(judge.get("benefit") or ""),
        "baseline": str(baselined.get("baseline") or ""),
        "plan": {"call_id": f"{topic}-plan-{cand['id'][:6]}", "response_hash": hashes["plan"], "response_text": texts["plan"], "actor": actors["plan"], "points": plan.get("points") or []},
        "execution": {"call_id": f"{topic}-exec-{cand['id'][:6]}", "response_hash": hashes["execution"], "response_text": texts["execution"], "actor": actors["execution"]},
        "baseline_call": {"call_id": f"{topic}-base-{cand['id'][:6]}", "response_hash": hashes["baseline"], "response_text": texts["baseline"], "actor": actors["baseline"]},
        "judge": {"call_id": f"{topic}-judge-{cand['id'][:6]}", "response_hash": hashes["judge"], "response_text": texts["judge"], "actor": actors["judge"], "match": str(judge.get("match") or "")},
        "reviewer": "local-r1929-four-stage",
        "reviewed_at": "2026-12-15T19:35:00+08:00",
        "source_support": {"source_id": cand["source_id"], "block_id": cand["block_id"]},
    }
    verdict = verify_candidate(cand, drill=drill)
    record = {
        "capability_id": cand["id"],
        "topic": topic,
        "epoch": epoch,
        "owner": owner,
        "source_id": cand["source_id"],
        "page_id": cand.get("page_id") or "",
        "page_no": cand["page_no"],
        "block_id": cand["block_id"],
        "hashes": hashes,
        "judge_match": str(judge.get("match") or ""),
        "points": plan.get("points") or [],
        "verdict": verdict["decision"],
        "reasons": verdict["reasons"][:3],
        "replayable": all((item_dir / s / "response.txt").is_file() for s in STAGES),
    }
    _atomic_write(done_path, json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    return record


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runtime", type=Path, default=Path("D:/tenderblueprint/out/仓颉蒸馏/runtime-r1929.json"))
    parser.add_argument("--markdown-root", type=Path, default=Path("D:/tenderblueprint/out/私有资料库/工程书籍"))
    parser.add_argument("--base", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--topics", default="scaffold:12,roof_waterproof:1,hvac_commissioning:1,schedule_resource:1")
    parser.add_argument("--turn", type=Path, default=Path("D:/tenderblueprint/out/仓颉蒸馏/s85/turn.json"))
    parser.add_argument("--owner", default="B")
    parser.add_argument("--epoch", type=int, default=None)
    parser.add_argument("--force", action="store_true", help="忽略断点重打")
    args = parser.parse_args(argv)
    local = os.environ.get("LOCALAPPDATA")
    base = args.base or ((Path(local) if local else Path.home()) / "TenderBlueprint")
    runtime = json.loads(args.runtime.read_text(encoding="utf-8"))
    endpoint = api_url(runtime)
    model = str(runtime.get("model") or "qwen35-local")
    books, pages = collect_markdown_books(args.markdown_root)
    held, iso = collect_held_isolated(base)
    held, iso = remap_pdf_page_ids(books, held, iso, base)
    blocks = usable_blocks(pages, books, held, iso)
    by_block = {b["block_id"]: b for b in blocks}
    framework = extract_candidates(blocks)["framework"]
    limits: dict[str, int] = {}
    for part in args.topics.split(","):
        if ":" in part:
            k, v = part.split(":", 1)
            limits[k.strip()] = int(v)
    summary: dict[str, dict] = {}
    tested_ids: set[str] = set()
    # 已测集扫 B 根全部历史批次(而非仅本轮目录),避免跨轮重复取证
    out_root = args.out_dir.parent
    if not out_root.is_dir():
        out_root = args.out_dir
    for verdict_path in out_root.rglob("verdict.json"):
        try:
            tested_ids.add(str(json.loads(verdict_path.read_text(encoding="utf-8")).get("capability_id") or ""))
        except (OSError, json.JSONDecodeError):
            continue
    # 跳过已测条目续选,避免跨轮重复取证同一批候选
    for topic, limit in limits.items():
        pat = re.compile("|".join(re.escape(w) for w in TOPIC_WORDS[topic]))
        picked = [
            c for c in framework
            if not c.get("missing_conditions") and pat.search(str(c.get("summary") or ""))
            and str(c.get("id")) not in tested_ids
        ][:limit]
        confirmed = 0
        reasons = Counter()
        for cand in picked:
            frag = by_block[str(cand["block_id"])]["text"][:900]
            epoch = args.epoch
            if epoch is None:
                epoch = int(json.loads(args.turn.read_text(encoding="utf-8")).get("epoch") or -1)
            try:
                record = run_one(
                    cand, frag, topic,
                    endpoint=endpoint, model=model,
                    item_dir=args.out_dir / topic / str(cand["id"]),
                    force=args.force,
                    turn_path=args.turn, owner=args.owner, epoch=epoch,
                )
                record.setdefault("epoch", epoch)
            except TurnLostError as exc:
                # 越轮中止:已落盘段保留为断点,本条不计完成,整批停止待新窗口
                record = {"verdict": "turn_lost", "reasons": [str(exc)[:120]]}
                (args.out_dir / "turn-lost.json").write_text(
                    json.dumps({"topic": topic, "capability_id": cand["id"], "reason": str(exc)[:200]}, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                break
            except Exception as exc:
                record = {"verdict": "api_error", "reasons": [type(exc).__name__]}
            if record.get("verdict") == "verified":
                confirmed += 1
            for r in record.get("reasons") or []:
                reasons[r] += 1
        summary[topic] = {"trials": len(picked), "confirmed": confirmed, "reasons": dict(reasons)}
    print(json.dumps({"round": "r1929", "topics": summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
