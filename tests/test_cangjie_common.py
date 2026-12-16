"""S73–S79 main 共享层合成验收（不接触私有正文）。

只用合成 Bundle、合成 evidence 与合成提示词，验证仓颉 2.5.0
共享校验、任务路由、评测生成与原版编译链路。私有批次由 A/B
两路本机脚本处理，main 按交接包顺序合入。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tenderblueprint.distill import cangjie_common as cj


CARD_TEXT = """## R — 原文 (Reading)

> 合成原文片段，仅用于本地测试夹具。

## I — 方法论骨架 (Interpretation)

把任务拆成输入、步骤、判停与输出四部分，缺输入时明确列待核，
不猜测数值，不把经验值写成已确认事实。

## A1 — 应用示例 (Application Example)

- 类型与来源：合成演练，非原书案例。
- 问题/输入：给定合成参数，按规则复算。
- 结论：输出检查表与完成标准。

## A2 — 触发场景 (Future Trigger)

用户提出与本能力关键词相关的工程任务时触发；纯信息查询不触发。
语言信号包括标题中的关键短语。

### 与相邻 skill 的区分

- 与同包兄弟能力的区别：输入契约与输出契约不同，按关键词区分。

## E — 可执行步骤 (Execution)

**必需输入**：任务对象、参数、单位与适用条件，缺失先询问。
**交付物与完成标准**：结构化结论，列明检查项、失败表现与待核项。

1. 核对必需输入
   - 完成标准：输入齐全或缺口已列明
2. 按步骤执行并记录分支
   - 完成标准：每步有可核查输出
   - 判停条件：关键参数缺失时停止并转待核

## B — 边界 (Boundary)

不要在缺少前提且结果会被当作正式结论时使用。
来源冲突时保留双方适用范围并列待核。
"""


def _capability(cap_id: str, slug: str, title: str, keywords: list[str]) -> dict:
    return {
        "capability_id": cap_id,
        "revision": 1,
        "status": "active",
        "slug": slug,
        "title": title,
        "importance": "high",
        "importance_rationale": "合成夹具：对应首批四任务之一，缺失会导致任务遗漏",
        "one_liner": f"按清单完成{title}并列明待核项",
        "intents": [f"完成{title}检查"],
        "keywords": keywords,
        "also_read": [],
        "card": f"cards/{slug}.md",
        "frontmatter": {
            "description": (
                f"用户需要{title}相关检查、清单或判定依据时使用；"
                "缺少工程参数或仅做纯信息查询时不使用。"
                "触发信号：" + "、".join(keywords[:2])
            ),
            "tags": ["synthetic"],
        },
        "source_evidence": [
            {"source_id": "cj-syn-001", "location": "合成夹具第 1 节"}
        ],
        "promotion": {
            "destination": "router",
            "gate": {
                "independent_intent": True,
                "independent_contract": True,
                "independent_run": True,
                "independent_reuse": True,
                "independent_eval": True,
            },
            "notes": "合成夹具，种子能力经路由入口可达",
        },
    }


def _write_bundle(root: Path) -> Path:
    bundle_dir = root / ".cangjie" / "capabilities"
    (bundle_dir / "cards").mkdir(parents=True, exist_ok=True)
    caps = [
        _capability(
            "cap.cj-synthetic.roofing-waterproofing",
            "roofing-waterproofing",
            "屋面防水检查",
            ["屋面防水", "卷材", "渗漏"],
        ),
        _capability(
            "cap.cj-synthetic.scaffold-check",
            "scaffold-check",
            "脚手架检查",
            ["脚手架", "连墙件", "扣件"],
        ),
    ]
    for cap in caps:
        (bundle_dir / cap["card"]).write_text(CARD_TEXT, encoding="utf-8")
    bundle = {
        "schema_version": 1,
        "bundle_id": "bundle.cj-synthetic",
        "book": {"title": "合成工程手册", "source_pack": "synthetic"},
        "entry": {
            "name": "cj-synthetic-entry",
            "description": "合成入口，用于验证仓颉编译链路：按任务关键词路由到对应合成能力卡，缺参数时列待核，不包含任何私有来源正文内容信息。",
            "core_principles": ["先核对必需输入", "缺失列待核不猜值", "输出须可核查"],
            "out_of_scope": ["纯信息查询", "缺少前提的正式结论"],
            "stop_conditions": ["关键参数缺失", "来源冲突未裁决"],
        },
        "router_entry": {
            "name": "cj-synthetic-router",
            "description": "合成来源路由入口：按任务关键词把请求分发到对应合成能力卡，近邻任务互斥，缺少前提时停止并列出待核缺口。",
        },
        "promotion_budget": 8,
        "capabilities": caps,
    }
    # 直接写 YAML 文本，避免测试环境缺少 PyYAML 时的写依赖问题。
    def dump_str(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)

    lines = [
        "schema_version: 1",
        "bundle_id: bundle.cj-synthetic",
        "book:",
        "  title: 合成工程手册",
        "  source_pack: synthetic",
        "entry:",
        f"  name: {dump_str(bundle['entry']['name'])}",
        f"  description: {dump_str(bundle['entry']['description'])}",
        "  core_principles:",
    ]
    lines += [f"    - {dump_str(item)}" for item in bundle["entry"]["core_principles"]]
    lines += ["  out_of_scope:", "    - 纯信息查询", "  stop_conditions:", "    - 关键参数缺失"]
    lines += [
        "router_entry:",
        f"  name: {dump_str(bundle['router_entry']['name'])}",
        f"  description: {dump_str(bundle['router_entry']['description'])}",
        "promotion_budget: 8",
        "capabilities:",
    ]
    for cap in caps:
        lines += [
            f"  - capability_id: {cap['capability_id']}",
            "    revision: 1",
            "    status: active",
            f"    slug: {cap['slug']}",
            f"    title: {dump_str(cap['title'])}",
            "    importance: high",
            f"    importance_rationale: {dump_str(cap['importance_rationale'])}",
            f"    one_liner: {dump_str(cap['one_liner'])}",
            "    intents:",
            f"      - {dump_str(cap['intents'][0])}",
            "    keywords:",
        ]
        lines += [f"      - {dump_str(kw)}" for kw in cap["keywords"]]
        lines += [
            "    also_read: []",
            f"    card: {cap['card']}",
            "    frontmatter:",
            f"      description: {dump_str(cap['frontmatter']['description'])}",
            "      tags: [synthetic]",
            "    source_evidence:",
            "      - source_id: cj-syn-001",
            "        location: 合成夹具第 1 节",
            "    promotion:",
            "      destination: router",
            "      gate:",
            "        independent_intent: true",
            "        independent_contract: true",
            "        independent_run: true",
            "        independent_reuse: true",
            "        independent_eval: true",
        ]
    (bundle_dir / "verified.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    destinations = {
        "destinations": {
            cap["capability_id"]: {"served_by": "cj-synthetic-router"} for cap in caps
        }
    }
    (bundle_dir / "destinations.json").write_text(
        json.dumps(destinations, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    book_root = root
    (book_root / "references.md").write_text("# 参考（合成）\n", encoding="utf-8")
    (book_root / "needs-review.md").write_text("# 待核（合成）\n", encoding="utf-8")
    (book_root / "GLOSSARY.md").write_text("# 术语（合成）\n", encoding="utf-8")
    (bundle_dir / "book").mkdir(parents=True, exist_ok=True)
    (bundle_dir / "book" / "overview.md").write_text("# 概览（合成）\n", encoding="utf-8")
    (bundle_dir / "book" / "glossary.md").write_text("# 术语（合成）\n", encoding="utf-8")
    evidence_rows = [
        {
            "capability_id": caps[0]["capability_id"],
            "source_id": "cj-hist-001",
            "source_sha256": "a" * 64,
            "locator": {"line_start": 1, "line_end": 9, "heading": "工程概况"},
            "review_status": "verified",
        },
        {
            "capability_id": caps[1]["capability_id"],
            "source_id": "cj-book-001",
            "source_sha256": "b" * 64,
            "locator": {"line_start": 10, "line_end": 20, "physical_page": 12},
            "review_status": "needs_review",
        },
    ]
    (book_root / "evidence.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in evidence_rows) + "\n",
        encoding="utf-8",
    )
    return bundle_dir


def test_source_id_stable_and_path_sensitive():
    first = cj.stable_source_id("history", "施工参考/合成.md", "a" * 64)
    again = cj.stable_source_id("history", "施工参考/合成.md", "a" * 64)
    other = cj.stable_source_id("history", "施工参考/合成二.md", "a" * 64)
    assert first == again
    assert first != other
    assert first.startswith("cj-hist-")


def test_evidence_row_validation():
    good = {
        "capability_id": "cap.cj-synthetic.roofing-waterproofing",
        "source_id": "cj-hist-001",
        "source_sha256": "a" * 64,
        "locator": {"line_start": 1, "line_end": 3},
        "review_status": "verified",
    }
    assert cj.validate_evidence_row(good, require_page=False) == []
    assert any(
        "physical_page" in err
        for err in cj.validate_evidence_row(good, require_page=True)
    )
    bad = dict(good, source_sha256="not-a-hash", review_status="ok")
    errors = cj.validate_evidence_row(bad)
    assert "evidence_sha_invalid" in errors
    assert "evidence_review_status_invalid" in errors


def test_handoff_linkage_pending_empty_and_mismatch(tmp_path):
    # S83 分级：pending 不计 verified；空包 actual 通过但无能力；
    # 未知 capability_id 证据记错配。
    bundle_dir = _write_bundle(tmp_path / "synthetic")
    book_root = tmp_path / "synthetic"
    rows = [
        {
            "capability_id": "cap.cj-synthetic.roofing-waterproofing",
            "source_id": "cj-hist-001",
            "source_sha256": "a" * 64,
            "locator": {"line_start": 1, "line_end": 9},
            "review_status": "pending",
        },
        {
            "capability_id": "cap.cj-synthetic.scaffold-check",
            "source_id": "cj-hist-002",
            "source_sha256": "b" * 64,
            "locator": {"line_start": 1, "line_end": 9},
            "review_status": "verified",
        },
        {
            "capability_id": "cap.unknown.cap",
            "source_id": "cj-hist-003",
            "source_sha256": "c" * 64,
            "locator": {"line_start": 1, "line_end": 9},
            "review_status": "verified",
        },
    ]
    (book_root / "evidence.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )
    report = cj.validate_handoff(bundle_dir, kind="history")
    assert report["structure_ok"] is True
    assert report["ok"] is False
    assert "evidence_unlinked_active" in report["errors"]
    assert "evidence_unknown_capability" in report["errors"]
    linkage = report["evidence"]["linkage"]
    assert linkage["verified_linked_count"] == 1
    assert linkage["unknown_evidence_ids"] == ["cap.unknown.cap"]

    empty_link = cj.validate_handoff_evidence_linkage([], [])
    assert empty_link["all_linked"] is False
    assert empty_link["active_count"] == 0


def test_promotion_gate_and_triple_verify_helpers():
    router_cap = {"promotion": {"destination": "router"}}
    assert cj.validate_promotion(router_cap) == []
    promoted_bad = {
        "promotion": {
            "destination": "promoted",
            "gate": {"independent_intent": True, "independent_contract": True},
        }
    }
    errors = cj.validate_promotion(promoted_bad)
    assert "promotion_gate_missing_independent_run" in errors
    record = {
        "decision": "verified",
        "V1": {"passed": True},
        "V2": {"passed": True},
        "V3": {"passed": True},
    }
    assert cj.validate_triple_verify_record(record) == []
    broken = dict(record, V2={"passed": False})
    assert "verify_v2_not_passed" in cj.validate_triple_verify_record(broken)


def test_scan_counts_are_desensitized(tmp_path):
    corpus = tmp_path / "out" / "私有资料库"
    (corpus / "施工参考").mkdir(parents=True)
    (corpus / "工程书籍").mkdir(parents=True)
    (tmp_path / ".gitignore").write_text("out/\n", encoding="utf-8")
    (corpus / "施工参考" / "合成一.md").write_text("# 标题\n正文行一\n正文行二\n", encoding="utf-8")
    (corpus / "工程书籍" / "合成书.md").write_text(
        "# 书名\npdf-page: 12\n正文\npdf-page: 13\n", encoding="utf-8"
    )
    report = cj.scan_corpus_counts(tmp_path)
    assert report["history"]["file_count"] == 1
    assert report["books"]["file_count"] == 1
    assert report["books"]["pdf_page_markers"] == 2
    assert report["ignored"]["ok"] is True
    dumped = json.dumps(report, ensure_ascii=False)
    assert "合成一" not in dumped
    assert "合成书" not in dumped


def test_bundle_handoff_routing_and_suite(tmp_path):
    bundle_dir = _write_bundle(tmp_path / "synthetic")
    report = cj.validate_handoff(bundle_dir, kind="history")
    # S83：合成夹具第二条 evidence 为 needs_review，结构通过不等于
    # 实际通过——未关联 verified 的 active 能力必须拦截。
    assert report["structure_ok"] is True, report["errors"]
    assert report["ok"] is False
    assert "evidence_unlinked_active" in report["errors"]
    assert report["evidence"]["linkage"]["verified_linked_count"] == 1
    assert report["evidence"]["linkage"]["all_linked"] is False
    assert report["capability_count"] == 2
    assert report["evidence"]["verified_rows"] == 1

    bundle = cj.load_yaml_file(bundle_dir / "verified.yaml")
    routed = cj.route_capabilities("请帮我检查屋面防水卷材的渗漏隐患", bundle["capabilities"])
    assert routed and routed[0]["slug"] == "roofing-waterproofing"
    assert cj.route_task("脚手架连墙件与扣件检查")["task_id"] == "scaffold"

    suite = cj.build_eval_suite(bundle, suite_id="synthetic-suite", target="cj-synthetic-router")
    expected = {case["expected"] for case in suite["trigger_cases"]}
    assert {"should_trigger", "should_not_trigger", "sibling"} <= expected
    assert suite["output_cases"]
    cj.write_json(tmp_path / "suite.json", suite)


def test_run_process_utf8_isolation_under_gbk(tmp_path, monkeypatch):
    """GBK 非 UTF-8 子进程隔离回归：父环境 PYTHONUTF8=0 时仍须正确解码中文。

    子进程以 GBK 代码页输出中文（PYTHONUTF8=0 时的默认行为），
    _run_process 须以进程级 env 覆盖为 UTF-8 并按 utf-8 解码，
    中文不乱码、不以替换字符冒充通过。
    """
    import sys

    monkeypatch.setenv("PYTHONUTF8", "0")
    monkeypatch.setenv("PYTHONIOENCODING", "gbk")
    # 子进程 print 服从其环境编码：父环境为 GBK 时若不覆盖会按 GBK 写出，
    # 父进程按 utf-8 解码必乱码；_run_process 覆盖 PYTHONUTF8=1 后子进程
    # 按 UTF-8 写出，中文完整解码且无替换字符。
    code = "print('中文探针台账:屋面防水')"
    result = cj._run_process([sys.executable, "-c", code], timeout=60)
    assert result["exit_code"] == 0, result
    assert "中文探针台账" in result["stdout_tail"], result
    assert "�" not in result["stdout_tail"], result


def test_cangjie_compile_and_trigger_prepare(tmp_path):
    try:
        cj.find_cangjie_root()
    except cj.CangjieError:
        pytest.skip("cangjie-skill 2.5.0 未安装")
    bundle_dir = _write_bundle(tmp_path / "synthetic")
    out_dir = tmp_path / "compiled"
    result = cj.run_cangjie_compile(bundle_dir, out_dir)
    assert result["exit_code"] == 0, result["stderr_tail"] + result["stdout_tail"]
    skill_files = sorted(out_dir.rglob("SKILL.md"))
    assert skill_files
    assert any("cj-synthetic-router" in path.read_text(encoding="utf-8")[:2000] for path in skill_files)

    bundle = cj.load_yaml_file(bundle_dir / "verified.yaml")
    suite = cj.build_eval_suite(bundle, suite_id="synthetic-suite", target="cj-synthetic-router")
    suite_path = tmp_path / "suite.json"
    cj.write_json(suite_path, suite)
    prep = cj.run_trigger_prepare(suite_path, ["cj-synthetic-router"], tmp_path / "trigger-tasks")
    assert prep["exit_code"] == 0, prep["stderr_tail"] + prep["stdout_tail"]
    out_prep = cj.run_output_prepare(suite_path, tmp_path / "output-tasks")
    assert out_prep["exit_code"] == 0, out_prep["stderr_tail"] + out_prep["stdout_tail"]
