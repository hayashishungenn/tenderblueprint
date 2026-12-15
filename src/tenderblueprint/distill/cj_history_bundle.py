"""S73 A 组仓颉蒸馏：Capability Bundle 构建、断点与原子发布（阶段 2–5 支路）。

产出（相对本路私有输出 ``history/``）：
- ``.cangjie/capabilities/verified.yaml``（仓颉 capability-bundle schema）
- ``cards/<slug>.md``（R/I/A1/A2/E/B 六段，卡正文不带 frontmatter）
- ``evidence.jsonl``（每行 capability_id/source_id/source_sha256/locator/
  review_status，locator 含行号范围）
- ``candidates.jsonl`` / ``rejected.jsonl``、``references.md``、
  ``needs-review.md``、``GLOSSARY.md``、``BOOK_OVERVIEW.md``、
  ``PIPELINE_STATE.md``、``coverage.jsonl``、``sources.jsonl``、``manifest.json``

纪律：能力按工程任务组织（进度资源、平面、质量安全等），同一任务
只生成一张卡（由 ``dedupe_candidates`` 保证规范件唯一）；案例标
来源或合成；确定性计算只引用已验证的 Python 能力（结构核查），
参数缺失列待核；无通过项时明确空结果，不编造可用卡。

本模块只写私有输出目录（调用方传入的 ``out_root``），默认不写仓库。
编译走仓颉原生 ``compile --bundle``（见 scripts/cj_history_run.py）。
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

from .cj_history_extract import (
    DECISION_NEEDS_REVIEW,
    DECISION_REJECTED,
    DECISION_REFERENCE,
    DECISION_VERIFIED,
    Candidate,
    Verification,
    dedupe_candidates,
    promotion_gate,
)
from .cj_history_inventory import SourceRecord

BUNDLE_ID = "bundle.cj-history"
BOOK_TITLE = "施工参考历史标书蒸馏（A 组）"
SOURCE_PACK = "history"
ROUTER_NAME = "cj-history-router"
ENTRY_NAME = "cj-history-workflow"

# 任务专题 → 稳定 slug（英文 kebab，供 capability_id 与文件名）。
_TOPIC_SLUG = {
    "进度资源": "schedule-resources",
    "流水施工": "flow-construction",
    "施工平面": "site-layout",
    "质量安全": "quality-safety",
    "季节措施": "seasonal-measures",
    "调试移交": "commissioning-handover",
    "屋面防水": "roof-waterproofing",
    "脚手架": "scaffold",
    "暖通调试": "hvac-commissioning",
    "分部分项工艺": "division-process",
    "施工部署": "construction-deployment",
}

_TOPIC_TITLE = {
    "进度资源": "进度与资源计划核查",
    "流水施工": "流水施工组织核查",
    "施工平面": "施工平面布置核查",
    "质量安全": "质量安全检查核查",
    "季节措施": "季节性施工措施核查",
    "调试移交": "调试与移交核查",
    "屋面防水": "屋面防水章节核查",
    "脚手架": "脚手架章节核查",
    "暖通调试": "暖通调试章节核查",
    "分部分项工艺": "分部分项工艺章节核查",
    "施工部署": "施工部署章节核查",
}


def topic_slug(topic: str) -> str:
    return _TOPIC_SLUG.get(topic, re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-") or "topic")


def topic_title(topic: str) -> str:
    return _TOPIC_TITLE.get(topic, f"{topic}章节核查")


# 专题差异化口径：结构提示 ≠ 真实工艺。每卡只承诺可定位核查，不承诺施工做法。
_TOPIC_DETAIL: dict[str, dict[str, str]] = {
    "进度资源": {
        "focus": "进度条目与资源表在同一章节中的对应关系",
        "inputs": "活动清单/资源峰值口径（项目库回填）",
        "stop": "只有横道图图片、无活动编号或日期口径不一致时",
        "output": "活动—资源对应表定位清单与缺口行号",
    },
    "流水施工": {
        "focus": "施工段划分、流水节拍与穿插顺序的标题层级对应",
        "inputs": "分段划分与节拍口径（项目库回填）",
        "stop": "仅有口号式流水描述、无分段或顺序定位时",
        "output": "分段顺序核查清单与不可定位段落行号",
    },
    "施工平面": {
        "focus": "平面布置章节与临设/堆场定位的标题和图注对应",
        "inputs": "现场尺寸与平面图定位（项目库回填）",
        "stop": "纯平面图无文字说明或尺寸口径缺失时",
        "output": "临设定位索引、缺图清单与待核尺寸行号",
    },
    "质量安全": {
        "focus": "质量/安全检查项与验收记录在章节中的配对位置",
        "inputs": "检查频次与验收口径（项目库和规范回填）",
        "stop": "只有原则口号、无检查对象或记录字段时",
        "output": "检查项—记录字段配对核查表与缺失行号",
    },
    "季节措施": {
        "focus": "雨季/冬季/夏季措施与对应季节章节的配对定位",
        "inputs": "季节窗口与气象口径（项目库回填）",
        "stop": "季节名称有、正文措施与时间窗脱节时",
        "output": "季节—措施配对清单与无正文季节行号",
    },
    "调试移交": {
        "focus": "调试步骤、验收条件与移交清单的顺序对应",
        "inputs": "系统调试范围与验收口径（项目库回填）",
        "stop": "只有移交结论、无调试步骤或验收字段时",
        "output": "调试—验收—移交链路定位清单与断点行号",
    },
    "屋面防水": {
        "focus": "屋面防水构造层次、材料与检查项的同章对应",
        "inputs": "构造层次与材料口径（项目库和规范回填）",
        "stop": "只有材料名称、无层次/搭接/收口定位时",
        "output": "构造层次同章核查清单、缺图节点与待核参数行号",
    },
    "脚手架": {
        "focus": "脚手架搭设章节与安全检查、卸料平台定位的对应",
        "inputs": "架体形式与安全口径（项目库和规范回填）",
        "stop": "只有架体名称、无搭设顺序或检查定位时",
        "output": "搭设—检查同章配对清单与待核构造行号",
    },
    "暖通调试": {
        "focus": "风/水系统调试步骤与参数记录字段的同章对应",
        "inputs": "系统范围与调试记录口径（项目库回填）",
        "stop": "只有设备清单、无调试步骤或记录字段时",
        "output": "调试步骤—记录字段配对清单与缺失行号",
    },
    "分部分项工艺": {
        "focus": "分部/分项标题与工序步骤、检查项的同章对应",
        "inputs": "工序划分与检查口径（项目库回填）",
        "stop": "只有标题目录、无工序正文时",
        "output": "工序—检查配对清单与无正文章节行号",
    },
    "施工部署": {
        "focus": "总体部署章节与阶段划分、资源总控口径的对应",
        "inputs": "阶段划分与总控口径（项目库回填）",
        "stop": "只有部署标题、无阶段或资源定位时",
        "output": "阶段—资源总控对应清单与待核行号",
    },
}
_TOPIC_DETAIL_DEFAULT = {
    "focus": "目标章节与相邻章节的对应关系",
    "inputs": "章节口径与记录字段（项目库回填）",
    "stop": "缺少可定位正文或口径不一致时",
    "output": "结构核查清单与待核行号",
}


def topic_detail(topic: str) -> dict[str, str]:
    return dict(_TOPIC_DETAIL.get(topic, _TOPIC_DETAIL_DEFAULT))


def _card_body(cand: Candidate, record: SourceRecord, *, synthetic: bool) -> str:
    """六段能力卡正文（无 frontmatter）。案例标来源或合成，数值不落地。

    结构提示卡：只承诺定位与配对核查，不写真实工艺、规范数值或项目承诺。
    同一专题不再按首条候选统一套模板，检查重点、输入、停用与输出逐卡区分。
    """
    topic = cand.task_topic
    title = topic_title(topic)
    detail = topic_detail(topic)
    case_note = (
        "合成演练：以虚构章节结构验证定位与配对动作；"
        "不冒充真实项目案例，数值一律待填变量。"
        if synthetic else
        f"来源案例锚点：{record.source_id} 第 {cand.line_start}–{cand.line_end} 行"
        "（仅作定位锚点；同章上下文回查，项目数值参数化，不直接套用旧项目参数）。"
    )
    variables = cand.variables or ["（无占位变量，项目参数待回填）"]
    return "\n".join([
        f"# {title}（结构提示）",
        "",
        "## R — 原文定位",
        "",
        f"- 来源：`{record.source_id}`，行号 {cand.line_start}–{cand.line_end}。",
        "- 本卡只提供结构定位，不复制规范数值、旧项目承诺或真实工艺步骤；"
        "原文数值转为待填变量，正文回原文件核对。",
        "",
        "## I — 自述",
        "",
        f"本卡核查{topic}章节中「{detail['focus']}」是否同章可定位。"
        "结论限结构提示（已定位/缺定位/口径待核），不评价施工做法是否正确。"
        "真实工艺须以现行规范、项目要求与有效补遗另行核定。",
        "",
        "## A1 — 案例",
        "",
        case_note,
        "",
        "## A2 — 未来触发",
        "",
        f"- 何时调用：编制或复核「{topic}」章节，需要{detail['focus']}定位时。",
        "- 语言信号：章节名/专题名 + 核查/复核/检查；关键词见 Bundle intents。",
        f"- 何时停用：{detail['stop']}；或仅需真实工艺结论时先停用本卡转项目核定。",
        "- 与相邻能力区分：本卡只做结构提示，不生成正文语义，不替代规范与人工签认；"
        "语义改写类候选进待核，不在本卡内完成。",
        "",
        "## E — 可执行步骤",
        "",
        f"1. 输入契约：章节正文（文件级）+ {detail['inputs']} + 必填变量 {variables}；"
        "定位缺失或口径缺失时停在待核，不猜值。",
        "2. 按标题层级定位目标章节，记录行号范围；表格按跨行范围登记续页与重复表头。",
        f"3. 围绕「{detail['focus']}」逐项配对定位；图仅保留定位行号，纯图无正文单列。",
        f"4. 输出契约：{detail['output']}；完成标准为每项结论可反查 source_id + 行号。",
        "5. 确定性动作由本地脚本复算（标题计数、表格跨度、内容哈希去重），"
        "脚本失败时整批退回，不输出半成品结论。",
        "",
        "## B — 边界",
        "",
        "- 本卡是结构提示，不是真实工艺：不搬用旧规范数值、旧工期/人数/承诺，数量与日期一律待填。",
        "- 不可辨公式、缺图单列；施工经验与书籍分歧时保留双方适用范围并列冲突。",
        "- 项目要求与有效补遗优先于本卡；知识验证不等于工程人工签认。",
        "",
        f"<!-- capability_id: cap.cj-history.{topic_slug(topic)} rev:1 topic:{topic} kind:structure-hint -->",
        "",
    ])


def build_bundle(
    *,
    records: list[SourceRecord],
    candidates: list[Candidate],
    verifications: dict[str, Verification],
    record_by_id: dict[str, SourceRecord],
    synthetic: bool = False,
) -> dict:
    """由验证通过的规范件候选构建 Bundle 结构与卡片正文。

    返回 dict：bundle（verified.yaml 内容）、cards（slug→正文）、
    evidence 行、references/needs-review/rejected 分流、统计。
    只认可 ``verified`` 决策；其余按四类分流，不进 active。
    """
    kept, merged = dedupe_candidates(candidates)
    verified_cands: list[tuple[Candidate, Verification]] = []
    references: list[dict] = []
    needs_review: list[dict] = []
    rejected: list[dict] = list(merged)
    for cand in kept:
        ver = verifications.get(cand.candidate_id)
        if ver is None:
            needs_review.append({**cand.to_dict(), "reason": "缺三重验证记录"})
            continue
        entry = {**cand.to_dict(), "decision": ver.decision, "reasons": ver.reasons}
        if ver.decision == DECISION_VERIFIED:
            verified_cands.append((cand, ver))
        elif ver.decision == DECISION_REFERENCE:
            references.append(entry)
        elif ver.decision == DECISION_NEEDS_REVIEW:
            needs_review.append(entry)
        elif ver.decision == DECISION_REJECTED:
            rejected.append(entry)

    capabilities: list[dict] = []
    cards: dict[str, str] = {}
    evidence: list[dict] = []
    seen_topics: set[str] = set()
    for cand, _ver in sorted(verified_cands, key=lambda x: x[0].candidate_id):
        record = record_by_id.get(cand.source_id)
        if record is None:
            rejected.append({**cand.to_dict(), "decision": "rejected", "reasons": ["证据源缺失"]})
            continue
        if cand.task_topic in seen_topics:
            # 同专题只保留一张卡（规范件按 candidate_id 序首件）
            rejected.append({**cand.to_dict(), "decision": "rejected",
                             "reasons": ["同专题重复规范件合并，已记 merged"]})
            continue
        seen_topics.add(cand.task_topic)
        slug = topic_slug(cand.task_topic)
        gate = promotion_gate(_ver, cand, budget_left=0)
        detail = topic_detail(cand.task_topic)
        capabilities.append({
            "capability_id": f"cap.cj-history.{slug}",
            "revision": 2,
            "status": "active",
            "slug": slug,
            "title": f"{topic_title(cand.task_topic)}（结构提示）",
            "importance": "high",
            "importance_rationale": "任务书首批四类（进度资源等）与常用章节核查直接对应，"
                                  "遗漏将导致覆盖诊断缺口；重要性以任务映射而非自评给出",
            "one_liner": f"定位{cand.task_topic}「{detail['focus']}」，输出结构提示清单（非真实工艺）",
            "intents": [f"{cand.task_topic}核查", f"{cand.task_topic}复核"],
            "keywords": [cand.task_topic, slug.replace("-", " "), "章节核查"],
            "also_read": [],
            "card": f"cards/{slug}.md",
            "resources": [],
            "frontmatter": {
                "description": f"何时用：编制或复核{cand.task_topic}章节、需要{detail['focus']}定位时。"
                               f"何时不用：{detail['stop']}；或需真实工艺/数值结论时。"
                               f"触发信号：{cand.task_topic}、章节核查、复核。",
                "tags": [cand.task_topic, "structure-hint"],
            },
            "source_evidence": [{
                "source_id": cand.source_id,
                "location": f"lines {cand.line_start}-{cand.line_end}",
            }],
            "promotion": gate,
        })
        cards[slug] = _card_body(cand, record, synthetic=synthetic)
        evidence.append({
            "capability_id": f"cap.cj-history.{slug}",
            "source_id": cand.source_id,
            "source_sha256": record.sha256,
            "locator": {
                "line_start": cand.line_start,
                "line_end": cand.line_end,
                "heading_count": len(record.headings),
            },
            # 与主线约定：evidence 按 capability_id 关联，仅 review_status=verified
            # 计入已复核覆盖；pending 仅审计定位，绝不当 verified 通过。
            "review_status": "pending",
            "capability_kind": "structure-hint",
        })

    # also_read：同 Bundle 内相邻专题互链（稀疏，不硬造）
    slugs = [c["slug"] for c in capabilities]
    for cap in capabilities:
        cap["also_read"] = [s for s in slugs if s != cap["slug"]][:2]

    bundle: dict | None = None
    if capabilities:
        bundle = {
            "schema_version": 1,
            "bundle_id": BUNDLE_ID,
            "book": {
                "title": BOOK_TITLE,
                "author": "未知（历史标书集合，无单一作者）",
                "source_pack": SOURCE_PACK,
            },
            "entry": {
                "name": ENTRY_NAME,
                "description": "施工参考历史标书结构核查工作流入口：按工程任务定位章节、"
                               "核查标题层级与表图行号、识别重复件，输出可反查覆盖报告；"
                               "不搬用旧项目数值与承诺，不替代项目要求与人工签认。",
                "core_principles": [
                    "先定位后结论：每项结论须反查 source_id 与行号范围",
                    "数值不落地：旧项目参数一律待填，禁止搬用规范数值结论",
                    "纯图与缺图单列，不据图生成正文结论",
                    "重复文本只提一次，全部出处保留在 evidence",
                    "参数缺失列待核，不以关键词模板伪造通过",
                ],
                "out_of_scope": ["语义改写与正文生成", "旧项目承诺与工期套用", "工程人工签认"],
                "stop_conditions": ["来源定位越界或缺哈希时停止", "纯图无正文时单列不生成卡"],
            },
            "router_entry": {
                "name": ROUTER_NAME,
                "description": "施工参考历史标书来源路由入口：按进度资源、平面、"
                               "质量安全等工程任务分发到对应结构核查能力卡；"
                               "无库或断源时明确降级为待核，不猜测内容。",
            },
            "promotion_budget": 8,
            "capabilities": capabilities,
        }

    verified_evidence = [e for e in evidence if e.get("review_status") == "verified"]
    return {
        "bundle": bundle,
        "cards": cards,
        "evidence": evidence,
        # 与主线约定分开计数：verified_evidence_count 只数已复核证据，
        # capability_count 是结构提示卡数，不冒充语义能力通过数。
        "verified_evidence_count": len(verified_evidence),
        "capability_count": len(capabilities),
        "verified_count": len(capabilities),
        "references": references,
        "needs_review": needs_review,
        "rejected": rejected,
        "candidate_count": len(candidates),
    }


def render_references_md(references: list[dict]) -> str:
    lines = ["# 参考内容（有依据但不执行）", ""]
    if not references:
        lines.append("（无）")
    for item in references:
        loc = item.get("locator", {})
        lines.append(f"- `{item.get('candidate_id')}` {item.get('title', '')} "
                     f"（{loc.get('source_id', '')} L{loc.get('line_start', '')}–{loc.get('line_end', '')}）")
    return "\n".join(lines) + "\n"


def render_needs_review_md(needs_review: list[dict]) -> str:
    lines = ["# 待核清单（不编译为 active 能力）", ""]
    if not needs_review:
        lines.append("（无）")
    for item in needs_review:
        loc = item.get("locator", {})
        reasons = "；".join(item.get("reasons") or ["—"])
        lines.append(f"- `{item.get('candidate_id')}` {item.get('title', '')} "
                     f"（{loc.get('source_id', '')} L{loc.get('line_start', '')}–{loc.get('line_end', '')}）：{reasons}")
    return "\n".join(lines) + "\n"


def render_glossary_md(topics: list[str]) -> str:
    lines = ["# 术语表（任务专题锚点）", ""]
    for topic in sorted(set(topics)):
        lines.append(f"- **{topic}**：以章节标题与行号范围为锚点的检索口径，"
                     f"定义回原文件正文核对，本表不搬用旧项目口径。")
    return "\n".join(lines) + "\n"


def atomic_publish(staging: Path, dest: Path) -> Path:
    """先写临时批次、验证后原子发布：staging 合法才替换 dest。

    dest 已存在时先整目录改名为备份再替换；失败不留半成品。
    """
    staging = Path(staging)
    dest = Path(dest)
    if not staging.is_dir():
        raise FileNotFoundError(f"staging 不存在: {staging}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    backup = dest.with_name(dest.name + ".bak")
    if dest.exists():
        if backup.exists():
            shutil.rmtree(backup)
        dest.rename(backup)
    try:
        staging.rename(dest)
    except OSError:
        if backup.exists() and not dest.exists():
            backup.rename(dest)
        raise
    if backup.exists():
        shutil.rmtree(backup, ignore_errors=True)
    return dest


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_jsonl(path: Path, rows: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    path.write_text(blob, encoding="utf-8")
    return sha256_text(blob)


def destinations_json(capabilities: list[dict]) -> dict:
    """destinations.json：每 active 能力恰好一个去向（promoted_to 或 served_by）。"""
    out: dict[str, dict] = {}
    for cap in capabilities:
        dest = (cap.get("promotion") or {}).get("destination", "router")
        if dest == "promoted":
            out[cap["capability_id"]] = {"promoted_to": cap["slug"]}
        else:
            out[cap["capability_id"]] = {"served_by": ROUTER_NAME}
    return out


__all__ = [
    "BOOK_TITLE",
    "BUNDLE_ID",
    "ENTRY_NAME",
    "ROUTER_NAME",
    "SOURCE_PACK",
    "atomic_publish",
    "build_bundle",
    "destinations_json",
    "render_glossary_md",
    "render_needs_review_md",
    "render_references_md",
    "sha256_text",
    "topic_slug",
    "topic_title",
    "write_jsonl",
]
