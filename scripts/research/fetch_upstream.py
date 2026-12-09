#!/usr/bin/env python3
"""Phase 0 上游仓库调研抓取器。

通过 GitHub REST API 登记仓库元数据、默认分支最新 commit、文件树与 README
快照，并合并人工/AI 核查结论（docs/research/assessments.json）。

用法：
    python scripts/research/fetch_upstream.py
    python scripts/research/fetch_upstream.py --only railwise-cn/tender-master

输出：
    docs/research/upstream-inventory.json
    docs/research/upstream-inventory.md
    docs/research/name-collisions.json
    docs/research/github-search-samples.json
    .research-cache/<owner>__<repo>.md   （README 快照，不入库）

不执行任何上游代码，不安装依赖，仅只读 API 查询。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "scripts" / "research" / "upstream-repos.json"
OUT_JSON = ROOT / "docs" / "research" / "upstream-inventory.json"
OUT_MD = ROOT / "docs" / "research" / "upstream-inventory.md"
OUT_COLLISIONS = ROOT / "docs" / "research" / "name-collisions.json"
OUT_SEARCH = ROOT / "docs" / "research" / "github-search-samples.json"
ASSESSMENTS_PATH = ROOT / "docs" / "research" / "assessments.json"
CACHE_DIR = ROOT / ".research-cache"

API = "https://api.github.com"
UA = "tenderblueprint-phase0-research/0.1"


def token() -> str:
    try:
        return subprocess.check_output(
            ["gh", "auth", "token"], text=True, encoding="utf-8"
        ).strip()
    except Exception as exc:  # pragma: no cover - 环境问题
        raise SystemExit(f"无法取得 GitHub token（需要已登录的 gh CLI）: {exc}")


TOKEN: str | None = None


def _token() -> str:
    global TOKEN
    if TOKEN is None:
        TOKEN = token()
    return TOKEN


def api(path: str, accept: str = "application/vnd.github+json", method: str = "GET"):
    url = path if path.startswith("http") else API + path
    req = urllib.request.Request(url, method=method)
    req.add_header("Authorization", f"Bearer {_token()}")
    req.add_header("Accept", accept)
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", UA)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                raw = resp.read()
                if accept.endswith("raw") or accept == "application/vnd.github.raw":
                    return resp.status, raw.decode("utf-8", errors="replace")
                return resp.status, json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429) and attempt < 2:
                reset = exc.headers.get("X-RateLimit-Reset")
                wait = 5
                if reset:
                    wait = max(5, min(60, int(reset) - int(time.time()) + 2))
                time.sleep(wait)
                continue
            body = exc.read().decode("utf-8", errors="replace")[:500]
            return exc.code, {"error": body}
        except Exception as exc:
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            return 0, {"error": str(exc)}
    return 0, {"error": "unreachable"}


def headings(md: str, limit: int = 40) -> list[str]:
    out = []
    in_fence = False
    for line in md.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^(#{1,4})\s+(.+?)\s*#*$", line)
        if m:
            out.append(f"{m.group(1)} {m.group(2)[:120]}")
            if len(out) >= limit:
                break
    return out


def excerpt(md: str, limit: int = 1200) -> str:
    text = md.strip()
    if not text:
        return ""
    return text[:limit]


def analyze_tree(tree: dict | None) -> dict:
    if not tree:
        return {}
    entries = tree.get("tree", []) or []
    paths = [e.get("path", "") for e in entries]
    lower = [p.lower() for p in paths]

    def any_path(pred) -> bool:
        return any(pred(p) for p in lower)

    skills = [p for p in paths if p.lower().endswith("skill.md")][:10]
    return {
        "file_count": len(entries),
        "tree_truncated": bool(tree.get("truncated")),
        "has_skill_md": bool(skills),
        "skill_md_paths": skills,
        "has_pyproject": any_path(lambda p: p.endswith("pyproject.toml")),
        "has_package_json": any_path(lambda p: p.endswith("package.json")),
        "has_tests": any_path(lambda p: p.startswith("test/") or p.startswith("tests/") or "/tests/" in p),
        "has_examples": any_path(lambda p: p.startswith("examples/") or "/examples/" in p),
        "has_ci": any_path(lambda p: p.startswith(".github/workflows/")),
        "has_docs": any_path(lambda p: p.startswith("docs/") or p.startswith("doc/")),
        "top_level": sorted({p.split("/")[0] for p in paths if p})[:40],
    }


def fetch_repo(item: dict) -> dict:
    full = item["name"]
    rec = dict(item)
    rec["canonical_url"] = f"https://github.com/{full}"
    rec["queried_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    status, repo = api(f"/repos/{full}")
    rec["api_status"] = status
    if status != 200 or not isinstance(repo, dict):
        rec["status"] = "not_found" if status == 404 else f"error_{status}"
        rec["error"] = str(repo)[:500] if isinstance(repo, dict) else ""
        return rec

    rec["status"] = "ok"
    for src, dst in [
        ("full_name", "full_name"),
        ("default_branch", "default_branch"),
        ("stargazers_count", "stars"),
        ("forks_count", "forks"),
        ("open_issues_count", "open_issues"),
        ("language", "language"),
        ("description", "description"),
        ("homepage", "homepage"),
        ("archived", "archived"),
        ("disabled", "disabled"),
        ("created_at", "created_at"),
        ("updated_at", "updated_at"),
        ("pushed_at", "pushed_at"),
        ("size", "size_kb"),
        ("topics", "topics"),
    ]:
        rec[dst] = repo.get(src)
    lic = repo.get("license") or {}
    rec["license"] = {
        "spdx_id": lic.get("spdx_id"),
        "name": lic.get("name"),
        "key": lic.get("key"),
    }

    branch = rec.get("default_branch") or "main"
    cstatus, commit = api(f"/repos/{full}/commits/{branch}")
    if cstatus == 200 and isinstance(commit, dict):
        rec["commit_sha"] = commit.get("sha")
        c = commit.get("commit") or {}
        rec["commit_date"] = (c.get("committer") or {}).get("date")
        rec["commit_message"] = (c.get("message") or "").splitlines()[0][:200]
    else:
        rec["commit_sha"] = None
        rec["commit_status"] = cstatus

    sha = rec.get("commit_sha")
    if sha:
        tstatus, tree = api(f"/repos/{full}/git/trees/{sha}?recursive=1")
        if tstatus == 200 and isinstance(tree, dict):
            rec["tree"] = analyze_tree(tree)
        else:
            rec["tree_status"] = tstatus

    rstatus, readme = api(f"/repos/{full}/readme", accept="application/vnd.github.raw")
    if rstatus == 200 and isinstance(readme, str):
        rec["readme"] = {
            "chars": len(readme),
            "headings": headings(readme),
            "excerpt": excerpt(readme),
        }
        safe = full.replace("/", "__")
        (CACHE_DIR / f"{safe}.md").write_text(readme, encoding="utf-8")
    else:
        rec["readme_status"] = rstatus
    return rec


def search_collisions(names: list[str]) -> list[dict]:
    results = []
    for name in names:
        q = urllib.parse.quote(f"{name} in:name")
        status, data = api(f"/search/repositories?q={q}&sort=stars&order=desc&per_page=5")
        item = {
            "query": name,
            "status": status,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "candidates": [],
        }
        if status == 200 and isinstance(data, dict):
            for r in data.get("items", []):
                lic = (r.get("license") or {}).get("spdx_id")
                item["candidates"].append(
                    {
                        "full_name": r.get("full_name"),
                        "html_url": r.get("html_url"),
                        "description": (r.get("description") or "")[:200],
                        "stars": r.get("stargazers_count"),
                        "pushed_at": r.get("pushed_at"),
                        "license": lic,
                        "archived": r.get("archived"),
                    }
                )
        results.append(item)
        time.sleep(2)
    return results


def search_keywords(terms: list[str]) -> list[dict]:
    results = []
    for term in terms:
        q = urllib.parse.quote(f"{term} in:name,description,readme")
        status, data = api(f"/search/repositories?q={q}&sort=stars&order=desc&per_page=10")
        item = {
            "query": term,
            "status": status,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "candidates": [],
        }
        if status == 200 and isinstance(data, dict):
            for r in data.get("items", []):
                lic = (r.get("license") or {}).get("spdx_id")
                item["candidates"].append(
                    {
                        "full_name": r.get("full_name"),
                        "html_url": r.get("html_url"),
                        "description": (r.get("description") or "")[:200],
                        "stars": r.get("stargazers_count"),
                        "pushed_at": r.get("pushed_at"),
                        "license": lic,
                        "archived": r.get("archived"),
                    }
                )
        results.append(item)
        time.sleep(2)
    return results


DEFAULT_ADOPTION = {
    "A": "待核查",
    "B": "候选依赖，待最小实验",
    "C": "仅参考",
    "C/B": "仅参考或备选",
    "A/C": "工作流参考，代码复用需确认",
}


def merge(records: list[dict], external: list[dict]) -> dict:
    assessments = {}
    if ASSESSMENTS_PATH.exists():
        assessments = json.loads(ASSESSMENTS_PATH.read_text(encoding="utf-8"))
    for rec in records:
        a = assessments.get(rec["name"], {})
        rec.update(a)
        rec.setdefault("adoption", DEFAULT_ADOPTION.get(rec.get("grade"), "待核查"))
        if "verification" not in rec:
            rec["verification"] = "metadata-only（README/文件树已抓取，尚未深度核查）"
    for ext in external:
        a = assessments.get(ext["name"], {})
        ext.update(a)
        ext.setdefault("status", "manual")
        ext.setdefault("adoption", DEFAULT_ADOPTION.get(ext.get("grade"), "待核查"))
        ext.setdefault("verification", "external（非 GitHub，未纳入自动抓取）")
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "method": "GitHub REST API v2022-11-28：仓库元数据、默认分支最新 commit、递归文件树、README 原文快照；仅只读查询，不执行上游代码。",
        "source_taskbook": "docs/requirements/tenderblueprint-taskbook.md",
        "records": records,
        "external": external,
    }


def md_table(recs: list[dict]) -> list[str]:
    lines = [
        "| 仓库 | 建议 | 可达 | Star | 最近推送 | 许可证 | 语言 | 最新 commit | 采用结论 | 备注 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in recs:
        lic = (r.get("license") or {}).get("spdx_id") or "无/未知"
        sha = (r.get("commit_sha") or "")[:7]
        url = r.get("canonical_url") or r.get("name")
        name = f"[{r['name']}]({url})" if r.get("canonical_url") else r["name"]
        raw_note = r.get("limitations") or r.get("focus") or ""
        if isinstance(raw_note, list):
            raw_note = "; ".join(str(x) for x in raw_note)
        note = str(raw_note).replace("|", "/")[:80]
        lines.append(
            f"| {name} | {r.get('grade','')} | {r.get('status','')} | {r.get('stars','') or ''} | "
            f"{(r.get('pushed_at') or '')[:10]} | {lic} | {r.get('language','') or ''} | {sha} | "
            f"{r.get('adoption','')} | {note} |"
        )
    return lines


def write_md(data: dict) -> None:
    records = data["records"]
    lines = [
        "# 上游项目登记表（Phase 0）",
        "",
        f"- 生成时间（UTC）：{data['generated_at']}",
        f"- 方法：{data['method']}",
        "- 说明：Star、维护时间等为查询时快照；能力结论以 README/文件树及最小实验为证据，未实测项明确标注。",
        "",
        "## 汇总",
        "",
        f"- GitHub 仓库：{len(records)} 个，其中可达 {sum(1 for r in records if r.get('status') == 'ok')} 个",
        f"- 非 GitHub 条目：{len(data['external'])} 个",
        "- 建议等级：A=重点复刻工作流/算法，B=候选依赖，C=仅参考，X=核查后不采用。",
        "",
        "| 等级 | 数量 |",
        "|---|---|",
    ]
    counts: dict[str, int] = {}
    for r in records:
        counts[r.get("grade", "?")] = counts.get(r.get("grade", "?"), 0) + 1
    for g in sorted(counts):
        lines.append(f"| {g} | {counts[g]} |")
    lines.append("")

    sections = {}
    for r in records:
        sections.setdefault(r["section"], []).append(r)
    titles = {
        "2.2": "中国标书编制、Agent Skill 与评审项目",
        "2.3": "重名项目与国际招投标项目",
        "2.4": "Typst、中文排版、演示文稿与跨 Harness",
        "2.5": "工程绘图、CAD、工期及资源计算",
        "2.6": "文档解析、结构化与质量检查",
    }
    for sec in sorted(sections):
        lines.append(f"## {sec} {titles.get(sec, '')}")
        lines.append("")
        lines.extend(md_table(sections[sec]))
        lines.append("")

    if data["external"]:
        lines.extend(
            [
                "## 非 GitHub 条目",
                "",
                "| 项目 | 平台 | 建议 | 采用结论 | 说明 |",
                "|---|---|---|---|---|",
            ]
        )
        for r in data["external"]:
            lines.append(
                f"| [{r['name']}]({r['url']}) | {r.get('platform','')} | {r.get('grade','')} | "
                f"{r.get('adoption','')} | {(r.get('limitations') or r.get('focus') or '')[:100]} |"
            )
        lines.append("")

    lines.extend(
        [
            "## 数据说明",
            "",
            "- 原始 JSON：`docs/research/upstream-inventory.json`；README 快照位于 `.research-cache/`（不入库）。",
            "- 人工核查结论：`docs/research/assessments.json`，按仓库名合并。",
            "- 未访问或已删除仓库保留在登记表并标注状态，不静默移除。",
            "- 公开 README 的能力描述不等于独立实测结果；依赖采用以 PoC 报告为准。",
        ]
    )
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*", help="仅抓取指定 owner/repo")
    parser.add_argument("--skip-search", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    (ROOT / "docs" / "research").mkdir(parents=True, exist_ok=True)
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    items = config["github"]
    if args.only:
        wanted = set(args.only)
        items = [i for i in items if i["name"] in wanted]
        if not items:
            raise SystemExit("--only 未匹配到任何仓库")

    records: list[dict] = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(fetch_repo, item): item["name"] for item in items}
        for i, fut in enumerate(as_completed(futures), 1):
            name = futures[fut]
            try:
                rec = fut.result()
            except Exception as exc:
                rec = {"name": name, "status": "error", "error": str(exc)}
            records.append(rec)
            print(f"[{i}/{len(items)}] {name}: {rec.get('status')} stars={rec.get('stars', '')}")

    records.sort(key=lambda r: r["name"].lower())
    data = merge(records, config.get("external", []))
    OUT_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    write_md(data)

    if not args.skip_search and not args.only:
        collisions = search_collisions(config.get("name_collisions", []))
        OUT_COLLISIONS.write_text(
            json.dumps(collisions, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        terms = [
            "标书",
            "技术标",
            "施工组织设计",
            "招投标",
            "bid review",
            "RFP evaluation",
            "tender generation",
            "construction tender",
            "procurement agent skill",
        ]
        samples = search_keywords(terms)
        OUT_SEARCH.write_text(
            json.dumps(samples, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"collisions -> {OUT_COLLISIONS}")
        print(f"search samples -> {OUT_SEARCH}")

    print(f"inventory -> {OUT_JSON}")
    print(f"markdown  -> {OUT_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
