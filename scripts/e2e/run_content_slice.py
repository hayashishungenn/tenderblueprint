#!/usr/bin/env python3
"""S06 数据驱动双模式正文切片：flow 案例 → 四件套 → brief 驱动正文/图册 → 双模式 PDF。

流程：
1. 物化案例项目（examples/<case>/input.json、expected.json、content-brief.json
   复制/写入项目 data/，init_project 建项目骨架）；
2. 调用 planning.work_packages.write_work_package_plans 生成
   analysis/work-packages.json、plans/flow.json、plans/handover.json、
   plans/labor.json（--variant b 时先按 brief.variants.b.payload_ops 改 payload
   并同步改评分权重）；
3. 读取 content-brief.json（章节/页规划、评分项、专业方法映射、变体说明），
   按编译结果生成 chapters/*.typ 与 pages/*.typ：工程量、工期、日期、人数、
   峰值、评分项、工作包编号/交接条件全部自编译文档注入，不手工抄固定页；
4. 配置 data/document_config.json 与 data/visual_config.json，调用
   build_document / build_visual 生成 A4（12–20 页）与 16:9
   （10–14 页）草稿 PDF；
5. 校验并写 summary.json（页数、尺寸、text_chars、block/page index、
   关键数字、synthetic/draft）。

全部合成数据；不冒充人工签认或正式交付；不编造规范号/数值；
正文只引用 hvac-mechanical / renovation 分册编号与方法。

S22a/S22d：默认输出只写仓库 .research-cache（或调用方显式 --project-dir）；
构建在同级暂存目录完成，摘要在发布前按最终目标路径生成，成功后经
备份+交换原子发布到目标，失败恢复并保留上一个成功版本与手工文件，
保留暂存副本，不清理用户目录；案例源目录 examples/<case> 只读，
任何指向仓库内 examples 等禁止根的 --project-dir 都被守卫拒绝。
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import re
import shutil
import sys
import uuid
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from tenderblueprint.planning.work_packages import (  # noqa: E402
    compile_work_package_plan,
    write_work_package_plans,
)
from tenderblueprint.typesetting.document import build_document  # noqa: E402
from tenderblueprint.typesetting.visual import build_visual  # noqa: E402
from tenderblueprint.workflow.state import (  # noqa: E402
    ProjectError,
    _has_ownership_marker,
    _has_project_state,
    _is_link_component,
    _lexical_absolute_no_resolve,
    _validate_cleanup_target,
    atomic_write_json,
    guarded_rmtree,
    init_project,
    mark_owned_directory,
    reset_owned_directory,
)

CASES = ("flow-hvac", "flow-building-renovation", "flow-building-general")
DEFAULT_DEST_BASE = ROOT / ".research-cache" / "content-slice"
FABRICATED_STD_RE = re.compile(r"\b(?:GB|GB/T|JGJ|CJJ|DL|SH|HG)\s*[- ]?\d", re.I)

# ---------------------------------------------------------------------------
# 工具：数字格式、Typst 转义、payload 变体操作
# ---------------------------------------------------------------------------


def fmt_num(value: object) -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value == int(value):
            return str(int(value))
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value)


def esc(text: object) -> str:
    """转义普通文本为 Typst markup 内容（禁止注入 #emph 等标记）。"""
    s = str(text if text is not None else "")
    s = s.replace("\\", "\\\\")
    for ch in "#$@*_`[]<>":
        s = s.replace(ch, "\\" + ch)
    return s.replace("\n", " ")


def typ_cell(text: object) -> str:
    return f"[{esc(text)}]"


def apply_variant_ops(payload: dict, ops: list[dict]) -> dict:
    """按 brief.variants.b.payload_ops 顺序改 payload 副本（不改源文件）。"""
    out = copy.deepcopy(payload)
    wp_by_id = {w.get("work_package_id"): w for w in out.get("work_packages", [])}
    boq_by_id = {b.get("item_id"): b for b in out.get("boq_items", [])}
    for op in ops:
        kind = op.get("op")
        if kind == "boq_quantity":
            boq_by_id[op["item_id"]]["quantity"] = op["value"]
        elif kind == "crew_headcount":
            wp = wp_by_id[op["work_package_id"]]
            wp["crew"]["members"][op.get("member_index", 0)]["headcount_per_shift"] = op["value"]
        elif kind == "material_quantity":
            wp = wp_by_id[op["work_package_id"]]
            wp["materials"][op.get("material_index", 0)]["quantity"] = op["value"]
        elif kind == "machinery":
            wp = wp_by_id[op["work_package_id"]]
            item = wp["machinery"][op.get("index", 0)]
            if "quantity" in op:
                item["quantity"] = op["quantity"]
            if "output_per_shift" in op:
                item["output_per_shift"] = op["output_per_shift"]
        elif kind == "resource_limit":
            for lim in out.get("resource_limits", []):
                if lim.get("limit_id") == op["limit_id"]:
                    lim["max_quantity"] = op["value"]
        elif kind == "deadline":
            out.setdefault("contract", {})["deadline_date"] = op["value"]
            for wp in out.get("work_packages", []):
                if wp.get("milestone") and wp.get("deadline_date"):
                    wp["deadline_date"] = op["value"]
        else:
            raise ValueError(f"未知 variant op: {kind!r}")
    return out


def effective_scoring(brief: dict, variant: str) -> list[dict]:
    items = copy.deepcopy(brief.get("scoring_items", []))
    if variant == "b":
        overrides = brief.get("variants", {}).get("b", {}).get("scoring_overrides", {})
        for item in items:
            if item["id"] in overrides:
                item["weight"] = overrides[item["id"]]
    total = sum(int(i["weight"]) for i in items)
    if total != 100:
        raise ValueError(f"评分权重合计须为 100，当前 {total}: {items}")
    return items


def wp_index(work_packages_doc: dict) -> dict[str, dict]:
    return {w["work_package_id"]: w for w in work_packages_doc.get("work_packages", [])}


def crew_summary(wp: dict) -> str:
    crew = wp.get("crew") or {}
    members = crew.get("members") or []
    if not members:
        return "里程碑（无班组）"
    return "、".join(
        f"{m.get('trade')} {fmt_num(m.get('headcount_per_shift'))} 人" for m in members
    )


def process_method(brief: dict, wp: dict) -> str:
    mapping = brief.get("process_method_map", {})
    return mapping.get(wp.get("process_id", ""), "按对应专业分册方法执行，参数待核实")


# ---------------------------------------------------------------------------
# 文档（A4）章节生成
# ---------------------------------------------------------------------------


class DocBuilder:
    def __init__(self) -> None:
        self.caption_no = 0
        self.figure_no = 0

    def table(self, headers: list[str], rows: list[list[str]], caption: str) -> list[str]:
        self.caption_no += 1
        n = len(headers)
        cols = "(" + ", ".join(["1fr"] * n) + ("," if n == 1 else "") + ")"
        head = ", ".join(typ_cell(h) for h in headers)
        lines = [f"#table(columns: {cols}, table.header(repeat: true, {head}),"]
        for row in rows:
            cells = ", ".join(typ_cell(c) for c in row)
            lines.append(f"  {cells},")
        lines.append(")")
        lines.append("#v(4pt)")
        lines.append(f'#align(center)[#text(size: 9pt)[表 {self.caption_no}　{esc(caption)}]]')
        lines.append("")
        return lines

    def figure_text(self, body: str, caption: str) -> list[str]:
        self.figure_no += 1
        return [
            f"#figure(block(fill: rgb(\"#F4F6F8\"), radius: 4pt, inset: 10pt)[{body}], caption: [图 {self.figure_no}　{esc(caption)}])",
            "",
        ]


def _para(text: str) -> str:
    return esc(text)


def render_chapters(
    brief: dict,
    docs: dict,
    variant: str,
    scoring: list[dict],
) -> dict[str, str]:
    """docs: {work_packages, flow, handover, labor} 编译文档。返回 {文件名: typst 内容}。"""
    wp_doc, flow, handover, labor = docs["work_packages"], docs["flow"], docs["handover"], docs["labor"]
    packages = wp_doc.get("work_packages", [])
    by_id = wp_index(wp_doc)
    deadline = flow.get("deadline_check", {}) or {}
    labor_totals = labor.get("totals", {}) or {}
    segments = flow.get("segments", []) or wp_doc.get("segments", [])
    seg_name = {s.get("segment_id"): s.get("name") for s in segments}
    schedule_acts = (flow.get("schedule") or {}).get("activities", []) or []
    sched_by_id = {a.get("id"): a for a in schedule_acts}
    edges = sorted(
        handover.get("edges", []),
        key=lambda e: (e.get("scheduled_start_date") or "", e.get("from_work_package_id") or ""),
    )
    chapters_meta = {c["id"]: c for c in brief.get("chapters", [])}
    out: dict[str, str] = {}

    def lead(ch_id: str) -> str:
        return chapters_meta.get(ch_id, {}).get("lead", "")

    def title_of(ch_id: str) -> str:
        return chapters_meta.get(ch_id, {}).get("title", ch_id)

    # ---- ch1 概况 ----
    b = DocBuilder()
    L: list[str] = ['#import "../base.typ": tb-block', '#tb-block("ch1-overview")', ""]
    L.append(f"= {esc(title_of('ch1'))}")
    L.append("")
    L.append(_para(lead("ch1")))
    L.append("")
    seg_desc = "；".join(
        f"{s.get('name')}（{s.get('segment_id')}，{s.get('location') or '位置待核实'}）" for s in segments
    )
    L.append(_para(
        f"本工程共划分 {len(segments)} 个施工段：{seg_desc}。"
        f"合同计划开始日期为 {deadline.get('project_start_date') or deadline.get('start_date')}，"
        f"合同截止日期为 {deadline.get('deadline_date')}，排程完成日期为 {deadline.get('project_finish_date')}，"
        f"总工期 {deadline.get('project_duration_workdays')} 个工作日（默认日历口径）。"
        "施工段顺序即流水段序，各段日历独立登记，跨段转场与段内工序均由工作包前置关系锁定，"
        "不以平面接近程度替代施工顺序。"
    ))
    L.append("")
    L.append(_para(
        "编制依据以本次招标范围、清单工程量、合同节点与已登记日历为准；"
        "专业方法引用 " + "、".join(brief.get("method_refs", [])) + "。"
        + brief.get("method_ref_note", "")
        + "本切片全部数量、日期与人数为合成数据，草稿文件不作为正式投标文件；"
        "假设与未知事项在第8章逐项登记，写明待核实责任与关闭条件。"
    ))
    L.append("")
    cal_rows = []
    for s in segments:
        cal_ids = sorted({by_id[w["work_package_id"]].get("calendar_id") for w in packages if w.get("segment_id") == s.get("segment_id")})
        cal_rows.append([s.get("segment_id"), s.get("name"), s.get("location") or "待核实", "、".join(c for c in cal_ids if c) or "默认日历"])
    L += b.table(["施工段", "名称", "位置", "工作日历"], cal_rows, "施工段划分与工作日历登记")
    L.append(_para(
        f"计划编译范围共 {len(packages)} 个工作包，其中里程碑 "
        f"{sum(1 for w in packages if w.get('milestone'))} 个。"
        f"名义工日合计 {fmt_num(labor_totals.get('man_days_nominal'))} 工日，"
        f"排程人日合计 {fmt_num(labor_totals.get('scheduled_person_days'))} 工日，"
        f"劳动力峰值 {fmt_num(labor_totals.get('labor_peak'))} 人（{labor_totals.get('labor_peak_date')}）。"
        "名义工日与排程人日的差额为工期取整留痕，按工作包逐项登记，不摊入正文数字。"
    ))
    L.append("")
    out["01-overview.typ"] = "\n".join(L)

    # ---- ch2 流水 ----
    b = DocBuilder()
    L = ['#import "../base.typ": tb-block', '#tb-block("ch2-flow")', ""]
    L.append(f"= {esc(title_of('ch2'))}")
    L.append("")
    L.append(_para(lead("ch2")))
    L.append("")
    flow_label = (flow.get("flow_type_labels") or {}).get(flow.get("flow_type"), flow.get("flow_type"))
    L.append(_para(
        f"本计划流水类型为{flow_label}（{flow.get('flow_type')}）。"
        "节拍矩阵由纳入流水的过程与全部施工段的单段工期构成；只出现在单个施工段的特殊过程"
        "脱离节拍矩阵单排，避免以统一节拍掩盖唯一工作面与窗口约束。"
    ))
    L.append("")
    beat_rows = []
    for proc in flow.get("processes", []):
        for beat in proc.get("segment_beats", []):
            beat_rows.append([
                proc.get("name"),
                seg_name.get(beat.get("segment_id"), beat.get("segment_id")),
                beat.get("work_package_id"),
                f"{fmt_num(beat.get('beat_days'))} 工作日",
                f"{fmt_num(beat.get('quantity'))} {beat.get('unit')}",
            ])
    L += b.table(["施工过程", "施工段", "工作包", "流水节拍", "工程量"], beat_rows, "流水节拍矩阵")
    steps = flow.get("steps", []) or []
    step_text = "；".join(
        f"{s.get('from_process')}转{s.get('to_process')}步距 {fmt_num(s.get('step_days'))} 工作日"
        f"（{seg_name.get(s.get('first_segment_id'), s.get('first_segment_id'))}首段排程开始差）"
        for s in steps
    )
    L.append(_para(f"各过程步距如下：{step_text}。步距为计划控制值，现场进场时间以交接检查合格为准，步距不足时不得以抢工跳过检查点。"))
    L.append("")
    specials = flow.get("special_activities", []) or []
    if specials:
        spec_rows = [[s.get("work_package_id"), s.get("name"), fmt_num(s.get("duration_days")), s.get("start_date") or "按计划", s.get("finish_date") or "按计划"] for s in specials]
        L.append(_para("脱离流水矩阵的特殊活动单排如下，其窗口与通道条件在第4章交接矩阵中逐项锁定："))
        L.append("")
        L += b.table(["工作包", "名称", "工期（工作日）", "开始", "完成"], spec_rows, "特殊活动单排计划")
    flow_boxes = " → ".join(esc(p.get("name", "")) for p in flow.get("processes", []) if p.get("in_flow_matrix", True))
    if flow_boxes:
        L += b.figure_text(flow_boxes, "施工过程流水顺序示意（节拍与步距见表）")
    out["02-flow.typ"] = "\n".join(L)

    # ---- ch3 工程量 ----
    b = DocBuilder()
    L = ['#import "../base.typ": tb-block', '#tb-block("ch3-quantities")', ""]
    L.append(f"= {esc(title_of('ch3'))}")
    L.append("")
    L.append(_para(lead("ch3")))
    L.append("")
    for seg in segments:
        sid = seg.get("segment_id")
        L.append(f"== {esc(seg.get('name'))}（{esc(sid)}）分段计划")
        L.append("")
        for wp in packages:
            if wp.get("segment_id") != sid and not wp.get("milestone"):
                continue
            if wp.get("milestone"):
                continue
            sched = sched_by_id.get(wp["work_package_id"], wp.get("schedule", {}))
            prod = wp.get("productivity") or {}
            cond = wp.get("completion_condition") or "按成果移交条件办理"
            chk = wp.get("check_point") or "无单独停检点，按过程检查办理"
            L.append(_para(
                f"{wp.get('name')}（{wp.get('work_package_id')}）：工程量 {fmt_num(wp.get('quantity'))} {wp.get('unit')}，"
                f"班组 {crew_summary(wp)}，生产率 {fmt_num(prod.get('value'))} {prod.get('unit')}（来源类型 {prod.get('source_type')}），"
                f"名义工日 {fmt_num(wp.get('man_days_nominal'))} 工日，工期 {fmt_num(wp.get('duration_days'))} 工作日，"
                f"计划 {sched.get('start_date')} 至 {sched.get('finish_date')}。"
                f"成果为{wp.get('deliverable') or '按清单完成面'}；交接条件：{cond}；检查点：{chk}。"
                f"施工方法参照{process_method(brief, wp)}。"
            ))
            L.append("")
    q_rows = []
    for wp in packages:
        sched = sched_by_id.get(wp["work_package_id"], wp.get("schedule", {}))
        q_rows.append([
            wp.get("work_package_id"),
            seg_name.get(wp.get("segment_id"), wp.get("segment_id") or "—"),
            "里程碑" if wp.get("milestone") else f"{fmt_num(wp.get('quantity'))} {wp.get('unit')}",
            crew_summary(wp),
            fmt_num(wp.get("duration_days")),
            sched.get("start_date") or "—",
            sched.get("finish_date") or "—",
        ])
    L += b.table(["工作包", "施工段", "工程量", "班组（人/班）", "工期（工作日）", "开始", "完成"], q_rows, "分段工程量与工作包计划总表")
    unit_totals: dict[str, float] = {}
    for wp in packages:
        if wp.get("milestone") or wp.get("quantity") is None:
            continue
        unit_totals[wp.get("unit")] = unit_totals.get(wp.get("unit"), 0) + float(wp["quantity"])
    unit_text = "；".join(f"{k} 合计 {fmt_num(v)} {k}" for k, v in sorted(unit_totals.items()))
    L.append(_para(f"按单位汇总的工程量为：{unit_text}。汇总口径只按量纲相同的清单项相加，不同量纲不合并；改量后本段汇总与上表同步更新。"))
    L.append("")
    out["03-quantities.typ"] = "\n".join(L)

    # ---- ch4 交接 ----
    b = DocBuilder()
    L = ['#import "../base.typ": tb-block', '#tb-block("ch4-handover")', ""]
    L.append(f"= {esc(title_of('ch4'))}")
    L.append("")
    L.append(_para(lead("ch4")))
    L.append("")
    e_rows = []
    for e in edges:
        e_rows.append([
            f"{e.get('from_work_package_id')} → {e.get('to_work_package_id')}",
            e.get("handover_object") or "按前置成果移交",
            e.get("completion_condition") or "见前置成果条件",
            e.get("check_point") or "过程检查",
            e.get("predecessor_finish_date") or "—",
            e.get("scheduled_start_date") or "—",
        ])
    L += b.table(["交接边（前置→后继）", "交接对象", "完成条件", "检查点", "前置完成日", "后继开始日"], e_rows, "工序交接矩阵")
    transfers = handover.get("segment_transfers", []) or []
    if transfers:
        t_text = "；".join(
            f"{seg_name.get(t.get('segment_id'), t.get('segment_id'))}于 {t.get('transfer_finish_date')} 完成段内收尾（{t.get('segment_complete_work_package_id')}）"
            for t in transfers
        )
        L.append(_para(f"施工段移交节点：{t_text}。段移交以段内最后工作包成果与记录齐备为准，日期为排程结果，签认状态见交接文件栏位。"))
        L.append("")
    out["04-handover.typ"] = "\n".join(L)

    # ---- ch5 进度 ----
    b = DocBuilder()
    L = ['#import "../base.typ": tb-block', '#tb-block("ch5-schedule")', ""]
    L.append(f"= {esc(title_of('ch5'))}")
    L.append("")
    L.append(_para(lead("ch5")))
    L.append("")
    s_rows = []
    for a in sorted(schedule_acts, key=lambda x: (x.get("start_date") or "", x.get("id") or "")):
        s_rows.append([
            a.get("id"),
            a.get("name"),
            fmt_num(a.get("duration")),
            a.get("start_date") or "—",
            a.get("finish_date") or "—",
            "关键" if a.get("critical") else "非关键",
            fmt_num(a.get("total_float", a.get("total_float_days"))),
        ])
    L += b.table(["工作包", "名称", "工期（工作日）", "开始", "完成", "关键路径", "总时差（工作日）"], s_rows, "进度计划与关键路径标识")
    critical = (flow.get("schedule") or {}).get("critical_activities") or wp_doc.get("critical_activities", [])
    L.append(_para(
        f"关键路径活动为：{'、'.join(critical)}。计划开始 {deadline.get('project_start_date')}，"
        f"计划完成 {deadline.get('project_finish_date')}，合同截止 {deadline.get('deadline_date')}，"
        f"总工期 {deadline.get('project_duration_workdays')} 个工作日（默认日历口径）。"
        "非关键活动时差仅为计划缓冲，班组转场与窗口条件未满足时不得以时差跳过交接检查。"
    ))
    L.append("")
    milestones = wp_doc.get("milestones", []) or []
    if milestones:
        m_rows = []
        for m in milestones:
            sched = sched_by_id.get(m.get("work_package_id") or m.get("id"), {})
            m_rows.append([m.get("work_package_id") or m.get("id"), m.get("name"), sched.get("finish_date") or sched.get("start_date") or "按计划", m.get("deliverable") or "记录齐备"])
        L += b.table(["里程碑", "名称", "完成日期", "成果"], m_rows, "里程碑节点计划")
    out["05-schedule.typ"] = "\n".join(L)

    # ---- ch6 劳动力 ----
    b = DocBuilder()
    L = ['#import "../base.typ": tb-block', '#tb-block("ch6-labor")', ""]
    L.append(f"= {esc(title_of('ch6'))}")
    L.append("")
    L.append(_para(lead("ch6")))
    L.append("")
    L.append(_para(
        f"劳动力峰值为 {fmt_num(labor_totals.get('labor_peak'))} 人，出现于 {labor_totals.get('labor_peak_date')}；"
        f"名义工日 {fmt_num(labor_totals.get('man_days_nominal'))} 工日，排程人日 {fmt_num(labor_totals.get('scheduled_person_days'))} 工日，"
        f"取整差额 {fmt_num(labor_totals.get('scheduled_minus_nominal'))} 工日。"
        "逐日人数由各工作包班组在排程区间内叠加得到，与第3章班组构成、第5章日期同源。"
    ))
    L.append("")
    d_rows = [[d.get("date"), fmt_num(d.get("person_days")), fmt_num(d.get("headcount_per_shift"))] for d in labor.get("daily_totals", [])]
    L += b.table(["日期", "人数（人日）", "班次人数"], d_rows, "逐日劳动力计划")
    by_trade = (labor.get("peaks") or {}).get("labor", {}).get("by_trade", {})
    t_rows = [[trade, fmt_num(info.get("peak")), info.get("peak_date")] for trade, info in sorted(by_trade.items())]
    if t_rows:
        L += b.table(["工种", "峰值人数", "峰值日期"], t_rows, "分工种峰值")
    mach = labor.get("machinery", []) or []
    if mach:
        m_text = "；".join(
            f"{m.get('name')} {fmt_num(m.get('quantity'))} {m.get('unit') or '台'}" for m in mach[:12]
        )
        L.append(_para(f"主要机械配置（按工作包登记汇总）：{m_text}。台班产量不足以覆盖工期内工程量时按不可行处理，不以加班假设替代产量复核。"))
        L.append("")
    mats = labor.get("materials", []) or []
    if mats:
        arr = [m for m in mats if m.get("arrival_date")]
        a_text = "；".join(f"{m.get('name')} {fmt_num(m.get('quantity'))} {m.get('unit')}（{m.get('arrival_date')} 到货）" for m in arr[:14])
        if a_text:
            L.append(_para(f"已登记到货安排：{a_text}。未登记到货日的材料按待核实登记，不编造到货日期；到货晚于对应工作包开始日时须调整到货或排程后重新编译。"))
            L.append("")
    out["06-labor.typ"] = "\n".join(L)

    # ---- ch7 质量安全 ----
    b = DocBuilder()
    L = ['#import "../base.typ": tb-block', '#tb-block("ch7-quality")', ""]
    L.append(f"= {esc(title_of('ch7'))}")
    L.append("")
    L.append(_para(lead("ch7")))
    L.append("")
    checks: dict[str, list[str]] = {}
    for e in edges:
        cp = e.get("check_point")
        if cp:
            checks.setdefault(cp, []).append(f"{e.get('from_work_package_id')}→{e.get('to_work_package_id')}")
    L.append(_para(
        "质量控制点由交接矩阵的检查点汇总形成，逐项对应移交边与成果记录："
        + ("；".join(f"{cp}（{len(v)} 条交接边）" for cp, v in sorted(checks.items())) or "按各包过程检查办理")
        + "。检查阈值、试验方法与判定数值待核实，核实前只执行检查程序与记录要求，不填经验限值。"
    ))
    L.append("")
    c_rows = [[cp, "、".join(v[:4]), "检查记录随成果移交"] for cp, v in sorted(checks.items())]
    if c_rows:
        L += b.table(["检查点", "对应交接边", "记录要求"], c_rows, "质量检查点与记录清单")
    quals = "；".join(f"{wp['work_package_id']}：{wp.get('deliverable') or '按清单完成面'}" for wp in packages if wp.get("deliverable"))
    L.append(_para(f"各工作包验收成果登记如下：{quals}。成果文件须注明来源图号或清单项编号，超差处置须有书面意见，不以现场经验放行。"))
    L.append("")
    unknowns = wp_doc.get("unknowns", []) or []
    if unknowns:
        u_text = "；".join(f"{u.get('id')}：{u.get('text')}" for u in unknowns)
        L.append(_para(f"安全与接口待核事项：{u_text}。上述事项未核实前按保守口径施工，涉及安全、法定资格与质量间歇的安排不作为工期压缩对象。"))
        L.append("")
    out["07-quality.typ"] = "\n".join(L)

    # ---- ch8 评分 ----
    b = DocBuilder()
    L = ['#import "../base.typ": tb-block', '#tb-block("ch8-scoring")', ""]
    L.append(f"= {esc(title_of('ch8'))}")
    L.append("")
    L.append(_para(lead("ch8")))
    L.append("")
    sc_rows = [[s["id"], s["name"], f"{fmt_num(s['weight'])} 分", s.get("responds_in", ""), s.get("evidence", "")] for s in scoring]
    L += b.table(["编号", "评分项", "分值", "响应位置", "证据口径"], sc_rows, "评分响应矩阵")
    if variant == "b":
        note = brief.get("variants", {}).get("b", {}).get("note", "")
        if note:
            L.append(_para(note))
            L.append("")
    assumptions = wp_doc.get("assumptions", []) or []
    a_text = "；".join(f"{a.get('id') or '假设'}：{a.get('text')}" for a in assumptions) or "无登记假设"
    L.append(_para(f"假设事项台账：{a_text}。假设只作为估算口径与风险提示，交付前须以定额、企业实绩或厂家文件回填。"))
    L.append("")
    unknowns = wp_doc.get("unknowns", []) or []
    u_text = "；".join(f"{u.get('id') or '未知'}：{u.get('text')}" for u in unknowns) or "无登记未知项"
    L.append(_para(f"未知事项台账：{u_text}。未知事项关闭前，正文相应结论保留待核实标注，不写成已确认事实。"))
    L.append("")
    L.append(_para(
        "本文件为合成数据草稿：正文与图册由同一编译结果生成，未经人工逐页视觉签认，不冒充正式交付文件；"
        "页码与章节对应关系以构建报告的页码索引为准，图册页码独立登记。"
    ))
    L.append("")
    out["08-scoring.typ"] = "\n".join(L)
    return out


# ---------------------------------------------------------------------------
# 16:9 页面生成
# ---------------------------------------------------------------------------


def _vis_table(headers: list[str], rows: list[list[str]]) -> str:
    n = len(headers)
    cols = "(" + ", ".join(["1fr"] * n) + ("," if n == 1 else "") + ")"
    head = ", ".join(typ_cell(h) for h in headers)
    lines = [f"#set text(size: 8.5pt)", f"#table(columns: {cols}, table.header(repeat: true, {head}),"]
    for row in rows:
        lines.append("  " + ", ".join(typ_cell(c) for c in row) + ",")
    lines.append(")")
    return "\n".join(lines)


def render_pages(brief: dict, docs: dict, variant: str, scoring: list[dict]) -> dict[str, str]:
    wp_doc, flow, handover, labor = docs["work_packages"], docs["flow"], docs["handover"], docs["labor"]
    packages = wp_doc.get("work_packages", [])
    by_id = wp_index(wp_doc)
    deadline = flow.get("deadline_check", {}) or {}
    totals = labor.get("totals", {}) or {}
    segments = flow.get("segments", []) or wp_doc.get("segments", [])
    seg_name = {s.get("segment_id"): s.get("name") for s in segments}
    schedule_acts = (flow.get("schedule") or {}).get("activities", []) or []
    sched_by_id = {a.get("id"): a for a in schedule_acts}
    edges = sorted(handover.get("edges", []), key=lambda e: (e.get("scheduled_start_date") or "", e.get("from_work_package_id") or ""))
    out: dict[str, str] = {}
    pages_meta = {p["id"]: p for p in brief.get("pages", [])}

    def head(idx: int, kind_title: str) -> str:
        return (
            '#import "../base.typ": tb-kicker, tb-title, tb-card\n'
            f"#tb-kicker[{esc(f'{idx:02d} / {kind_title}') }]\n"
            f"#tb-title[{esc(kind_title)}]\n"
        )

    for idx, pmeta in enumerate(brief.get("pages", []), 1):
        kind, title = pmeta.get("kind"), pmeta.get("title")
        L = head(idx, title)
        if kind == "cover_metrics":
            metrics = [
                (str(deadline.get("project_start_date")), "计划开始"),
                (str(deadline.get("project_finish_date")), "计划完成"),
                (f"{fmt_num(deadline.get('project_duration_workdays'))} 工作日", "总工期（默认历口径）"),
                (f"{fmt_num(totals.get('labor_peak'))} 人", "劳动力峰值"),
                (f"{fmt_num(totals.get('scheduled_person_days'))} 工日", "排程人日"),
                (f"{fmt_num(totals.get('man_days_nominal'))} 工日", "名义工日"),
                (f"{len(packages)} 个", "工作包（含里程碑）"),
                (f"{len(segments)} 个", "施工段"),
            ]
            cards = ", ".join(f'tb-card([{esc(v)}], [{esc(k)}])' for v, k in metrics)
            L += f"#grid(columns: (1fr, 1fr, 1fr, 1fr), gutter: 8pt, {cards})\n\n"
            seg_text = "；".join(f"{s.get('name')}（{s.get('segment_id')}）" for s in segments)
            unit_totals: dict[str, float] = {}
            for wp in packages:
                if wp.get("milestone") or wp.get("quantity") is None:
                    continue
                unit_totals[wp.get("unit")] = unit_totals.get(wp.get("unit"), 0) + float(wp["quantity"])
            unit_text = "；".join(f"{k} 合计 {fmt_num(v)} {k}" for k, v in sorted(unit_totals.items()))
            L += esc(f"施工段：{seg_text}。合同截止 {deadline.get('deadline_date')}；按单位汇总工程量：{unit_text}。汇总只按相同量纲相加，与文字型第3章同源；本页指标与文字型第1章同源，全部为合成草稿数据。") + "\n"
        elif kind == "segments_flow":
            flow_label = (flow.get("flow_type_labels") or {}).get(flow.get("flow_type"), flow.get("flow_type"))
            L += esc(f"流水类型：{flow_label}。施工段顺序即流水段序，各段timeline由排程开始与完成日期界定。") + "\n\n"
            rows = []
            for s in segments:
                tl = s.get("timeline", [])
                starts = [t.get("start_date") for t in tl if t.get("start_date")]
                finishes = [t.get("finish_date") for t in tl if t.get("finish_date")]
                rows.append([s.get("segment_id"), s.get("name"), s.get("location") or "待核实", min(starts) if starts else "—", max(finishes) if finishes else "—", fmt_num(len(tl))])
            L += _vis_table(["段", "名称", "位置", "首包开始", "段内完成", "工作包数"], rows) + "\n"
        elif kind == "beats":
            rows = []
            for proc in flow.get("processes", []):
                beats = "；".join(f"{seg_name.get(bt.get('segment_id'), bt.get('segment_id'))} {fmt_num(bt.get('beat_days'))} 工作日（{bt.get('work_package_id')}）" for bt in proc.get("segment_beats", []))
                rows.append([proc.get("name"), beats])
            L += _vis_table(["施工过程", "各段节拍"], rows) + "\n\n"
            steps = flow.get("steps", []) or []
            L += esc("步距：" + "；".join(f"{s.get('from_process')}→{s.get('to_process')} {fmt_num(s.get('step_days'))} 工作日" for s in steps) + "。") + "\n"
        elif kind == "quantities":
            rows = []
            for wp in packages:
                if wp.get("milestone"):
                    rows.append([wp.get("work_package_id"), "里程碑", "0", "—"])
                else:
                    rows.append([wp.get("work_package_id"), wp.get("name"), f"{fmt_num(wp.get('quantity'))} {wp.get('unit')}", f"{fmt_num(wp.get('duration_days'))} 工作日 · {crew_summary(wp)}"])
            L += _vis_table(["工作包", "名称", "工程量", "工期与班组"], rows) + "\n"
        elif kind == "handover":
            rows = [[f"{e.get('from_work_package_id')}→{e.get('to_work_package_id')}", e.get("completion_condition") or e.get("handover_object") or "按成果移交", e.get("scheduled_start_date") or "—"] for e in edges[:10]]
            L += _vis_table(["交接边", "完成条件", "后继开始"], rows) + "\n\n"
            L += esc(f"共 {len(edges)} 条交接边，本页按后继开始日期列前10条；完整矩阵见文字型第4章。检查点示例：{'；'.join(sorted({e.get('check_point') for e in edges if e.get('check_point')}))[:180]}。") + "\n"
        elif kind == "schedule":
            rows = [[a.get("id"), a.get("start_date") or "—", a.get("finish_date") or "—", "关键" if a.get("critical") else "—", fmt_num(a.get("duration"))] for a in sorted(schedule_acts, key=lambda x: (x.get("start_date") or "", x.get("id") or ""))]
            L += _vis_table(["工作包", "开始", "完成", "关键", "工期"], rows) + "\n\n"
            L += esc(f"计划完成 {deadline.get('project_finish_date')}，合同截止 {deadline.get('deadline_date')}，总工期 {fmt_num(deadline.get('project_duration_workdays'))} 工作日。") + "\n"
        elif kind == "labor_peak":
            cards = ", ".join([
                f'tb-card([{esc(fmt_num(totals.get("labor_peak")) + " 人")}], [劳动力峰值])',
                f'tb-card([{esc(str(totals.get("labor_peak_date")))}], [峰值日期])',
                f'tb-card([{esc(fmt_num(totals.get("scheduled_person_days")) + " 工日")}], [排程人日])',
                f'tb-card([{esc(fmt_num(totals.get("man_days_nominal")) + " 工日")}], [名义工日])',
            ])
            L += f"#grid(columns: (1fr, 1fr, 1fr, 1fr), gutter: 8pt, {cards})\n\n"
            rows = [[d.get("date"), fmt_num(d.get("person_days"))] for d in labor.get("daily_totals", [])]
            L += _vis_table(["日期", "人数（人日）"], rows) + "\n"
        elif kind == "labor_trades":
            by_trade = (labor.get("peaks") or {}).get("labor", {}).get("by_trade", {})
            rows = [[trade, fmt_num(info.get("peak")), info.get("peak_date")] for trade, info in sorted(by_trade.items())]
            L += _vis_table(["工种", "峰值人数", "峰值日期"], rows) + "\n\n"
            emach = (labor.get("peaks") or {}).get("equipment", {}).get("by_trade", {})
            L += esc("机械峰值：" + "；".join(f"{k} {fmt_num(v.get('peak'))} 台（{v.get('peak_date')}）" for k, v in sorted(emach.items()))[:220] + "。") + "\n"
        elif kind == "quality":
            cp_list = sorted({e.get("check_point") for e in edges if e.get("check_point")})
            rows = [[cp, "随成果移交检查记录"] for cp in cp_list[:10]]
            L += _vis_table(["检查点", "记录要求"], rows) + "\n\n"
            L += esc(f"共登记 {len(cp_list)} 类检查点；阈值与判定数值待核实，核实前执行检查程序与记录要求，不填经验限值。方法参照：{'、'.join(brief.get('method_refs', []))}。") + "\n"
        elif kind == "safety":
            unknowns = wp_doc.get("unknowns", []) or []
            rows = [[u.get("id"), u.get("text")] for u in unknowns] or [["待核实", "安全与在用限制按项目资料核实后登记"]]
            L += _vis_table(["编号", "待核实事项"], rows) + "\n\n"
            cal_names = "；".join(f"{c.get('calendar_id')}：{c.get('name')}" for c in wp_doc.get("calendars", []))
            L += esc(f"日历窗口：{cal_names}。在用限制、通行与夜间许可未核实前按保守口径执行。") + "\n"
        elif kind == "acceptance":
            rows = []
            for m in wp_doc.get("milestones", []):
                sched = sched_by_id.get(m.get("work_package_id") or m.get("id"), {})
                rows.append([m.get("work_package_id") or m.get("id"), m.get("name"), sched.get("finish_date") or sched.get("start_date") or "按计划"])
            L += _vis_table(["里程碑", "名称", "完成日期"], rows) + "\n\n"
            transfers = handover.get("segment_transfers", []) or []
            L += esc("段移交：" + "；".join(f"{seg_name.get(t.get('segment_id'), t.get('segment_id'))} {t.get('transfer_finish_date')}" for t in transfers) + "；正式签认栏位保留，未签认不冒充已交接。") + "\n"
        elif kind == "scoring":
            rows = [[s["id"], s["name"], f"{fmt_num(s['weight'])} 分", s.get("responds_in", "")] for s in scoring]
            L += _vis_table(["编号", "评分项", "分值", "响应位置"], rows) + "\n\n"
            if variant == "b":
                L += esc(brief.get("variants", {}).get("b", {}).get("note", "")) + "\n\n"
            L += esc("本图册为合成草稿，未经人工逐页视觉签认，不冒充正式交付；假设与未知事项见文字型第8章台账。") + "\n"
        else:
            L += esc(f"本页数据待生成（kind={kind}）。") + "\n"
        out[f"{idx:02d}.typ"] = L
    return out


# ---------------------------------------------------------------------------
# 物化、构建、摘要与校验
# ---------------------------------------------------------------------------


def _cache_roots() -> list[Path]:
    """显式声明的固定缓存根：禁止根豁免只认这里（不认目标父目录）。"""
    return [ROOT / ".research-cache", Path.home() / ".cache" / "tenderblueprint"]


def _cleanup_roots(dest: Path, case_dir: Path) -> tuple[list[Path], list[Path]]:
    """物化清理的允许/禁止根（缓存根模型：允许根可位于仓库禁止根内部）。

    允许根显式包含默认缓存 ``.research-cache``、用户缓存与目标父目录
    （调用方显式指定的 --project-dir，供仓库外输出使用）；禁止根为
    仓库根、案例源目录与 examples 根。S22d 起目标父目录只作 allowed，
    不参与禁止根豁免——禁止根豁免只认 _cache_roots() 中的固定缓存根，
    故 ``--project-dir examples/flow-hvac/sub`` 即使父目录在 allowed
    内、目录里有标记或有效状态，也会被守卫拒绝。
    """
    allowed = [
        ROOT / ".research-cache",
        Path.home() / ".cache" / "tenderblueprint",
        dest.resolve().parent,
    ]
    forbidden = [ROOT.resolve(), case_dir.resolve(), (ROOT / "examples").resolve()]
    return allowed, forbidden


def materialize(case: str, dest: Path) -> Path:
    case_dir = (ROOT / "examples" / case).resolve()
    allowed, forbidden = _cleanup_roots(dest, case_dir)
    try:
        reset_owned_directory(
            dest,
            allowed_roots=allowed,
            ownership="marker",
            forbidden_roots=forbidden,
            cache_roots=_cache_roots(),
        )
    except ProjectError as exc:
        raise ValueError(f"[{exc.code}] {exc}") from exc
    dest = dest.expanduser().resolve()
    init_project(dest, name=f"S06 内容切片 {case}")
    mark_owned_directory(dest)
    (dest / "data").mkdir(parents=True, exist_ok=True)
    for src_name, dst_name in (("input.json", "flow-input.json"), ("expected.json", "flow-expected.json"), ("content-brief.json", "content-brief.json")):
        shutil.copyfile(case_dir / src_name, dest / "data" / dst_name)
    return dest


def _discard_staging(staging: Path, case_dir: Path) -> None:
    """失败后尽力清理暂存目录（守卫校验失败不删除任何内容，只吞清理错误）。

    只用于构建阶段失败（暂存尚不是完整发布副本）时清理半成品；发布
    阶段失败不得调用本函数——暂存是新版唯一副本，删掉会同时丢失
    新版与可重试的现场（S22d P1-1）。
    """
    try:
        allowed, forbidden = _cleanup_roots(staging, case_dir)
        guarded_rmtree(
            staging,
            allowed_roots=allowed,
            ownership="marker",
            forbidden_roots=forbidden,
            cache_roots=_cache_roots(),
        )
    except Exception:
        pass


def _publish_staging(staging: Path, dest: Path, case_dir: Path) -> Path:
    """原子发布暂存成功产物（S22d）：同父目录备份 + 交换，失败恢复旧版。

    顺序：先校验目标位置与旧目标的归属证明（守卫校验，不过不删任何
    内容）；旧目标存在时先改名为 ``<dest>.bak-<uuid>``，再把暂存改名
    为目标；成功后经守卫删除备份。任一步失败都尝试把备份改名回目标、
    保留暂存不删除（暂存是新版副本，调用方不得再清理它），上抛原异常。
    因此 move/摘要等后续失败不会同时丢旧版与新版，手工文件随旧版
    完整恢复（D09）。摘要在发布前已按最终目标路径写进暂存，本函数
    不做任何发布后字符串改写。
    """
    allowed, forbidden = _cleanup_roots(dest, case_dir)
    cache_roots = _cache_roots()
    lexical_dest = _lexical_absolute_no_resolve(dest)
    dest_resolved = dest.expanduser().resolve()
    # 校验目标落点（位置/禁止根/逐组件链接）；旧目标另须有归属证明且
    # 内部不得藏有链接，与 guarded_rmtree 删除前的判定一致。
    try:
        _validate_cleanup_target(
            lexical_dest, allowed, forbidden_roots=forbidden, cache_roots=cache_roots
        )
    except ProjectError as exc:
        raise ValueError(f"[{exc.code}] {exc}") from exc
    dest_exists = lexical_dest.exists() or lexical_dest.is_symlink()
    if dest_exists:
        if _is_link_component(lexical_dest) or dest_resolved.is_file():
            raise ValueError(
                f"[unsafe_cleanup] 拒绝发布覆盖非目录/链接目标: {dest_resolved}"
            )
        if not (_has_ownership_marker(dest_resolved) or _has_project_state(dest_resolved)):
            raise ValueError(
                f"[unsafe_cleanup] 拒绝发布覆盖无归属证明的旧目标: {dest_resolved}"
                f"（缺 {'.tenderblueprint-owned'} 或有效 project-state.json）"
            )
        for child in dest_resolved.rglob("*"):
            if _is_link_component(child):
                raise ValueError(
                    f"[unsafe_cleanup] 拒绝发布覆盖含符号链接/junction 的旧目标: {dest_resolved}（链接: {child}）"
                )
    dest_resolved.parent.mkdir(parents=True, exist_ok=True)
    staging_resolved = staging.expanduser().resolve()
    backup = dest_resolved.parent / f"{dest_resolved.name}.bak-{uuid.uuid4().hex[:12]}"
    moved_old = False
    try:
        if dest_exists:
            shutil.move(str(dest_resolved), str(backup))
            moved_old = True
        shutil.move(str(staging_resolved), str(dest_resolved))
    except BaseException:
        # 恢复旧版：备份还在且目标缺失（或目标是未完成的半成品）时
        # 把备份改名回目标；暂存原样保留不删除。
        if moved_old and backup.exists():
            if dest_resolved.exists() or dest_resolved.is_symlink():
                if _is_link_component(dest_resolved):
                    dest_resolved.unlink()
                elif dest_resolved.is_dir():
                    shutil.rmtree(dest_resolved, ignore_errors=True)
                else:
                    dest_resolved.unlink(missing_ok=True)
            try:
                shutil.move(str(backup), str(dest_resolved))
            except Exception:
                pass  # 恢复失败时备份仍在同目录，旧版副本不丢失
        raise
    if moved_old and backup.exists():
        try:
            guarded_rmtree(
                backup,
                allowed_roots=allowed,
                ownership="marker",
                forbidden_roots=forbidden,
                cache_roots=cache_roots,
            )
        except Exception:
            # 发布已成功：备份是本进程刚改名的旧版副本，用标准库删除
            # 收尾（其内部链接已在发布前校验过）；失败只留下同目录备份，
            # 不回滚已发布的新版。
            shutil.rmtree(backup, ignore_errors=True)
    return dest_resolved


def load_compiler_docs(project: Path) -> dict:
    def load(rel: str) -> dict:
        return json.loads((project / rel).read_text(encoding="utf-8"))

    return {
        "work_packages": load("analysis/work-packages.json"),
        "flow": load("plans/flow.json"),
        "handover": load("plans/handover.json"),
        "labor": load("plans/labor.json"),
    }


def key_numbers(docs: dict, scoring: list[dict]) -> dict:
    wp_doc, flow, labor = docs["work_packages"], docs["flow"], docs["labor"]
    deadline = flow.get("deadline_check", {}) or {}
    totals = labor.get("totals", {}) or {}
    by_unit: dict[str, float] = {}
    packages: dict[str, dict] = {}
    for wp in wp_doc.get("work_packages", []):
        packages[wp["work_package_id"]] = {
            "quantity": wp.get("quantity"), "unit": wp.get("unit"),
            "duration_days": wp.get("duration_days"),
        }
        if not wp.get("milestone") and wp.get("quantity") is not None:
            by_unit[wp.get("unit")] = by_unit.get(wp.get("unit"), 0) + float(wp["quantity"])
    return {
        "start_date": deadline.get("project_start_date") or deadline.get("start_date"),
        "deadline_date": deadline.get("deadline_date"),
        "finish_date": deadline.get("project_finish_date"),
        "duration_workdays": deadline.get("project_duration_workdays"),
        "labor_peak": totals.get("labor_peak"),
        "labor_peak_date": totals.get("labor_peak_date"),
        "scheduled_person_days": totals.get("scheduled_person_days"),
        "man_days_nominal": totals.get("man_days_nominal"),
        "quantities_by_unit": {k: (int(v) if float(v).is_integer() else v) for k, v in sorted(by_unit.items())},
        "packages": packages,
        "scoring_weights": {s["id"]: s["weight"] for s in scoring},
    }


def _sub_typ_text(project: Path, sub: str) -> str:
    d = project / sub
    if not d.is_dir():
        return ""
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(d.glob("*.typ")))


def _all_typ_text(project: Path) -> str:
    return "\n".join(_sub_typ_text(project, sub) for sub in ("chapters", "pages"))


def _num_eq(actual: object, expected: float) -> bool:
    try:
        return abs(float(actual) - float(expected)) < 1e-9  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


def _load_json_from(path: Path, label: str):
    assert path.is_file(), f"{label} 缺失: {path}"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AssertionError(f"{label} JSON 解析失败: {path}: {exc}") from exc


def _registry_items(data: object, label: str) -> list:
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    raise AssertionError(f"{label} 必须是数组或 items 数组，实际 {type(data).__name__}: {path_hint(data)}")


def path_hint(data: object) -> str:
    return repr(data)[:120]


def _block_entry_pages(entry: dict) -> list[int]:
    pages: list[int] = []
    for key in ("pages", "pdf_pages", "page"):
        value = entry.get(key)
        if isinstance(value, list):
            pages.extend(p for p in value if isinstance(p, int) and not isinstance(p, bool))
        elif isinstance(value, int) and not isinstance(value, bool):
            pages.append(value)
    return sorted(set(pages))


def _verify_response_matrix(project: Path, scoring: list[dict]) -> dict:
    """矩阵行页码逐项与 block-page-index 对齐（S14 R05/R06）。"""
    matrix = _load_json_from(
        project / "analysis" / "response-matrix.json", "analysis/response-matrix.json"
    )
    assert isinstance(matrix, dict), "analysis/response-matrix.json 必须是对象"
    block_index = _load_json_from(
        project / "build" / "document" / "block-page-index.json",
        "build/document/block-page-index.json",
    )
    assert isinstance(block_index, list), "build/document/block-page-index.json 必须是数组"
    page_by_block: dict[str, list[int]] = {}
    for entry in block_index:
        assert isinstance(entry, dict) and entry.get("block_id"), (
            f"build/document/block-page-index.json 条目缺少 block_id: {entry!r}"
        )
        pages = _block_entry_pages(entry)
        if pages:
            merged = sorted(set(page_by_block.get(str(entry["block_id"]), [])) | set(pages))
            page_by_block[str(entry["block_id"])] = merged
    blocks = _registry_items(
        _load_json_from(project / "data" / "content_blocks.json", "data/content_blocks.json"),
        "data/content_blocks.json",
    )
    linked_req: dict[str, list[str]] = {}
    linked_crit: dict[str, list[str]] = {}
    for block in blocks:
        assert isinstance(block, dict) and block.get("block_id"), (
            f"data/content_blocks.json 条目缺少 block_id: {block!r}"
        )
        for rid in block.get("requirement_ids") or []:
            linked_req.setdefault(str(rid), []).append(str(block["block_id"]))
        for cid in block.get("criterion_ids") or []:
            linked_crit.setdefault(str(cid), []).append(str(block["block_id"]))
    requirements = _registry_items(
        _load_json_from(project / "data" / "requirements.json", "data/requirements.json"),
        "data/requirements.json",
    )
    rows = matrix.get("rows")
    assert isinstance(rows, list), "analysis/response-matrix.json 字段 rows 必须是数组"
    summary = matrix.get("summary")
    assert isinstance(summary, dict), "analysis/response-matrix.json 缺少 summary 对象"
    weight_by_id = {str(s["id"]): s["weight"] for s in scoring}
    crit_rows = [r for r in rows if r.get("kind") == "criterion"]
    req_rows = [r for r in rows if r.get("kind") == "requirement"]
    assert len(crit_rows) == len(scoring), (
        f"analysis/response-matrix.json 评分行数 {len(crit_rows)} 与评分项数 {len(scoring)} 不一致"
    )
    assert len(req_rows) == len(requirements), (
        f"analysis/response-matrix.json 要求行数 {len(req_rows)} 与 data/requirements.json 项数 {len(requirements)} 不一致"
    )
    seen_crit: set[str] = set()
    for row in rows:
        kind = row.get("kind")
        assert kind in ("requirement", "criterion"), (
            f"analysis/response-matrix.json 行 kind 异常: {kind!r}（{row.get('id')!r}）"
        )
        row_id = str(row.get("id") or "")
        linked = (linked_req if kind == "requirement" else linked_crit).get(row_id, [])
        assert set(row.get("content_blocks") or []) == set(linked), (
            f"analysis/response-matrix.json 行 {kind} {row_id} 字段 content_blocks="
            f"{row.get('content_blocks')} 与 data/content_blocks.json 关联 {linked} 不一致"
        )
        expected_pages = sorted({p for bid in linked for p in page_by_block.get(bid, [])})
        assert row.get("pdf_pages") == expected_pages, (
            f"analysis/response-matrix.json 行 {kind} {row_id} 字段 pdf_pages={row.get('pdf_pages')} "
            f"与 build/document/block-page-index.json 派生页码 {expected_pages} 不一致"
        )
        expected_page = expected_pages[0] if expected_pages else None
        assert row.get("pdf_page") == expected_page, (
            f"analysis/response-matrix.json 行 {kind} {row_id} 字段 pdf_page={row.get('pdf_page')} "
            f"与期望最小页 {expected_page} 不一致"
        )
        expected_source = "blocks" if expected_pages else "unavailable"
        assert row.get("page_source") == expected_source, (
            f"analysis/response-matrix.json 行 {kind} {row_id} 字段 page_source={row.get('page_source')} "
            f"与期望 {expected_source} 不一致"
        )
        assert row.get("page_mapping") == ("content_block" if expected_pages else "unavailable"), (
            f"analysis/response-matrix.json 行 {kind} {row_id} 字段 page_mapping={row.get('page_mapping')} 与期望不一致"
        )
        if kind == "criterion":
            assert row_id not in seen_crit, f"analysis/response-matrix.json 评分行重复: {row_id}"
            seen_crit.add(row_id)
            assert row_id in weight_by_id, f"analysis/response-matrix.json 含未知评分项行: {row_id}"
            assert _num_eq(row.get("max_score"), float(weight_by_id[row_id])), (
                f"analysis/response-matrix.json 行 criterion {row_id} 字段 max_score={row.get('max_score')} "
                f"与有效权重 {weight_by_id[row_id]} 不一致"
            )
    assert summary.get("requirements") == len(req_rows), (
        f"analysis/response-matrix.json summary.requirements={summary.get('requirements')} 与要求行数 {len(req_rows)} 不一致"
    )
    assert summary.get("criteria") == len(crit_rows), (
        f"analysis/response-matrix.json summary.criteria={summary.get('criteria')} 与评分行数 {len(crit_rows)} 不一致"
    )
    assert summary.get("content_blocks") == len(blocks), (
        f"analysis/response-matrix.json summary.content_blocks={summary.get('content_blocks')} 与块数 {len(blocks)} 不一致"
    )
    assert summary.get("page_index_available") == bool(page_by_block), (
        f"analysis/response-matrix.json summary.page_index_available={summary.get('page_index_available')} "
        f"与 block-page-index 是否非空 {bool(page_by_block)} 不一致"
    )
    expected_covered = sum(1 for r in crit_rows if r.get("scoreable"))
    assert summary.get("criteria_covered") == expected_covered, (
        f"analysis/response-matrix.json summary.criteria_covered={summary.get('criteria_covered')} 与行 scoreable 计数 {expected_covered} 不一致"
    )
    no_evidence = {str(r.get("id")) for r in crit_rows if not r.get("evidence_complete")}
    assert set(matrix.get("criteria_without_evidence") or []) == no_evidence, (
        f"analysis/response-matrix.json 字段 criteria_without_evidence={matrix.get('criteria_without_evidence')} "
        f"与行 evidence_complete 派生 {sorted(no_evidence)} 不一致"
    )
    assert summary.get("criteria_without_evidence") == len(no_evidence), (
        f"analysis/response-matrix.json summary.criteria_without_evidence={summary.get('criteria_without_evidence')} 与派生计数 {len(no_evidence)} 不一致"
    )
    return matrix


def _verify_scoring_report(
    project: Path, scoring: list[dict], criteria_by_id: dict, rules: dict
) -> dict:
    """评分报告逐项与 criteria.json、scoring_rules.json、有效权重对齐（R05）。"""
    report = _load_json_from(
        project / "review" / "scoring-report.json", "review/scoring-report.json"
    )
    assert isinstance(report, dict), "review/scoring-report.json 必须是对象"
    total_weight = sum(float(s["weight"]) for s in scoring)
    assert report.get("criteria_count") == len(scoring), (
        f"review/scoring-report.json 字段 criteria_count={report.get('criteria_count')} 与评分项数 {len(scoring)} 不一致"
    )
    assert _num_eq(report.get("total_max"), total_weight), (
        f"review/scoring-report.json 字段 total_max={report.get('total_max')} 与有效权重合计 {total_weight} 不一致"
    )
    assert _num_eq(report.get("declared_total"), total_weight), (
        f"review/scoring-report.json 字段 declared_total={report.get('declared_total')} 与有效权重合计 {total_weight} 不一致"
    )
    assert _num_eq(rules.get("declared_total"), total_weight), (
        f"data/scoring_rules.json 字段 declared_total={rules.get('declared_total')} 与有效权重合计 {total_weight} 不一致"
    )
    expected_low = sum(
        float(c.get("score_low")) if c.get("score_low") is not None else 0.0
        for c in criteria_by_id.values()
    )
    expected_high = sum(
        float(c.get("score_high")) if c.get("score_high") is not None else float(c.get("max_score") or 0)
        for c in criteria_by_id.values()
    )
    assert _num_eq(report.get("certain_score"), expected_low), (
        f"review/scoring-report.json 字段 certain_score={report.get('certain_score')} 与 data/criteria.json score_low 合计 {expected_low} 不一致"
    )
    assert _num_eq(report.get("conservative_low"), expected_low), (
        f"review/scoring-report.json 字段 conservative_low={report.get('conservative_low')} 与 data/criteria.json score_low 合计 {expected_low} 不一致"
    )
    assert _num_eq(report.get("optimistic_high"), expected_high), (
        f"review/scoring-report.json 字段 optimistic_high={report.get('optimistic_high')} 与 data/criteria.json score_high 合计 {expected_high} 不一致"
    )
    # 合成样稿只声明理论区间，所有评分项均未提供经复核的证据。
    assert _num_eq(report.get("coverage"), 0.0), (
        f"review/scoring-report.json 无证据样稿覆盖率应为 0，实际 {report.get('coverage')}"
    )
    assert sorted(report.get("unknown_ids", [])) == sorted(criteria_by_id), (
        f"review/scoring-report.json 待核项与样稿评分项不一致：{report.get('unknown_ids')}"
    )
    detail = report.get("criteria")
    assert isinstance(detail, dict), "review/scoring-report.json 字段 criteria 必须是对象"
    for s in scoring:
        sid = str(s["id"])
        entry = detail.get(sid)
        assert isinstance(entry, dict), f"review/scoring-report.json 字段 criteria.{sid} 缺失"
        crit = criteria_by_id[sid]
        assert _num_eq(entry.get("max_score"), float(s["weight"])), (
            f"review/scoring-report.json 字段 criteria.{sid}.max_score={entry.get('max_score')} 与有效权重 {s['weight']} 不一致"
        )
        assert _num_eq(entry.get("score_low"), float(crit.get("score_low") or 0)), (
            f"review/scoring-report.json 字段 criteria.{sid}.score_low={entry.get('score_low')} 与 data/criteria.json score_low={crit.get('score_low')} 不一致"
        )
        assert _num_eq(entry.get("score_high"), float(crit.get("score_high") or 0)), (
            f"review/scoring-report.json 字段 criteria.{sid}.score_high={entry.get('score_high')} 与 data/criteria.json score_high={crit.get('score_high')} 不一致"
        )
    blocker_issues = [
        i for i in (report.get("issues") or []) if isinstance(i, dict) and i.get("severity") == "blocker"
    ]
    assert not blocker_issues, (
        f"review/scoring-report.json 字段 issues 含 blocker: {blocker_issues}"
    )
    assert report.get("blockers") is False, (
        f"review/scoring-report.json 字段 blockers={report.get('blockers')} 与期望 False 不一致"
    )
    return report


def _verify_review_plan(project: Path, matrix: dict | None, present: dict[str, bool]) -> dict:
    """复核报告摘要与响应矩阵 blockers、产物哈希逐项对齐（R05）。"""
    review = _load_json_from(project / "review" / "review-plan.json", "review/review-plan.json")
    assert isinstance(review, dict), "review/review-plan.json 必须是对象"
    if matrix is not None:
        matrix_blockers = (matrix.get("summary") or {}).get("blockers")
        assert review.get("blockers") == matrix_blockers, (
            f"review/review-plan.json 字段 blockers={review.get('blockers')} 与 "
            f"analysis/response-matrix.json summary.blockers={matrix_blockers} 不一致"
        )
    artifacts = review.get("artifacts") or {}
    rel_by_name = {
        "response_matrix": "analysis/response-matrix.json",
        "scoring_report": "review/scoring-report.json",
    }
    for name, rel in rel_by_name.items():
        assert artifacts.get(name) == present.get(name, False), (
            f"review/review-plan.json 字段 artifacts.{name}={artifacts.get(name)} 与产物 {rel} 是否存在 {present.get(name, False)} 不一致"
        )
    hashes = review.get("artifact_sha256") or {}
    for name, rel in rel_by_name.items():
        if not present.get(name):
            continue
        recorded = hashes.get(name)
        if not recorded:
            continue
        actual = hashlib.sha256((project / rel).read_bytes()).hexdigest()
        assert recorded == actual, (
            f"review/review-plan.json 字段 artifact_sha256.{name}={recorded} 与 {rel} 实际 SHA-256 {actual} 不一致（产物已变更，须重跑 review）"
        )
    return review


def verify(
    project: Path,
    brief: dict,
    docs: dict,
    variant: str,
    scoring: list[dict],
    build: bool,
    pipeline: bool = False,
) -> dict:
    """逐项比对正文、图册、评分输入、矩阵与报告（S14 R05）。

    pipeline=False 时为结构校验：正文/图册分源文本、criteria.json 与
    scoring_rules.json 必查；管线产物（矩阵/评分/复核报告）存在时一并
    逐项比对。pipeline=True 时三份管线产物缺失直接失败（不得跳过）。
    run_slice 在 pipeline 模式下先跑管线再调用本函数。
    """
    kn = key_numbers(docs, scoring)
    doc_text = _sub_typ_text(project, "chapters")
    vis_text = _sub_typ_text(project, "pages")
    brief_text = json.dumps(brief, ensure_ascii=False)
    assert not FABRICATED_STD_RE.search(brief_text), "content-brief 含疑似编造的标准号"
    sources = (
        ("正文 chapters/*.typ", doc_text),
        ("图册 pages/*.typ", vis_text),
    )
    for label, text in sources:
        assert text.strip(), f"{label} 无源文件（为空）"
        assert not FABRICATED_STD_RE.search(text), f"{label} 含疑似编造的标准号"
    # 1) key_numbers 全部数值分别出现在正文与图册源文本（不得合并抽查）。
    needles: list[tuple[str, str]] = []
    for field in ("start_date", "deadline_date", "finish_date", "labor_peak_date"):
        value = kn.get(field)
        if value not in (None, ""):
            needles.append((f"key_numbers.{field}", str(value)))
    for field in (
        "duration_workdays",
        "labor_peak",
        "scheduled_person_days",
        "man_days_nominal",
    ):
        value = kn.get(field)
        if value is not None:
            needles.append((f"key_numbers.{field}", fmt_num(value)))
    for unit, value in sorted((kn.get("quantities_by_unit") or {}).items()):
        needles.append((f"key_numbers.quantities_by_unit[{unit}]", fmt_num(value)))
    for pid in sorted(kn.get("packages") or {}):
        pkg = kn["packages"][pid] or {}
        if pkg.get("quantity") is not None:
            needles.append((f"key_numbers.packages[{pid}].quantity", fmt_num(pkg["quantity"])))
        if pkg.get("duration_days") is not None:
            needles.append((f"key_numbers.packages[{pid}].duration_days", fmt_num(pkg["duration_days"])))
    for field, needle in needles:
        for label, text in sources:
            assert needle in text, f"{label} 缺少数值字段 {field}={needle}"
    for s in scoring:
        for label, text in sources:
            assert s["id"] in text, f"{label} 缺少评分项编号字段 scoring[{s['id']}].id"
            assert s["name"] in text, f"{label} 缺少评分项名称字段 scoring[{s['id']}].name={s['name']}"
            assert f"{fmt_num(s['weight'])} 分" in text, (
                f"{label} 评分项 {s['id']} 字段 weight={fmt_num(s['weight'])} 的分值未注入"
            )
    # 2) 评分输入逐项等于 effective_scoring（b 变参覆盖后的有效权重）。
    criteria_items = _registry_items(
        _load_json_from(project / "data" / "criteria.json", "data/criteria.json"),
        "data/criteria.json",
    )
    assert len(criteria_items) == len(scoring), (
        f"data/criteria.json 项数 {len(criteria_items)} 与评分项数 {len(scoring)} 不一致"
    )
    criteria_by_id: dict[str, dict] = {}
    for entry in criteria_items:
        assert isinstance(entry, dict), f"data/criteria.json 条目必须是对象: {entry!r}"
        cid = str(entry.get("criterion_id") or "")
        assert cid, f"data/criteria.json 条目缺少 criterion_id: {entry!r}"
        assert cid not in criteria_by_id, f"data/criteria.json 评分项重复: {cid}"
        criteria_by_id[cid] = entry
    expected_ids = {str(s["id"]) for s in scoring}
    assert set(criteria_by_id) == expected_ids, (
        f"data/criteria.json 评分项集合 {sorted(criteria_by_id)} 与有效评分项 {sorted(expected_ids)} 不一致"
    )
    rules = _load_json_from(project / "data" / "scoring_rules.json", "data/scoring_rules.json")
    assert isinstance(rules, dict), "data/scoring_rules.json 必须是对象"
    total_weight = sum(float(s["weight"]) for s in scoring)
    assert _num_eq(rules.get("declared_total"), total_weight), (
        f"data/scoring_rules.json 字段 declared_total={rules.get('declared_total')} 与有效权重合计 {total_weight} 不一致"
    )
    assert rules.get("precision") == 2, (
        f"data/scoring_rules.json 字段 precision={rules.get('precision')} 与期望 2 不一致"
    )
    for s in scoring:
        sid = str(s["id"])
        crit = criteria_by_id[sid]
        weight = float(s["weight"])
        assert _num_eq(crit.get("max_score"), weight), (
            f"data/criteria.json 评分项 {sid} 字段 max_score={crit.get('max_score')} 与 effective_scoring（变参 {variant}）权重 {weight} 不一致"
        )
        assert _num_eq(crit.get("score_low"), 0.0), (
            f"data/criteria.json 评分项 {sid} 字段 score_low={crit.get('score_low')} 与期望 0 不一致"
        )
        assert _num_eq(crit.get("score_high"), weight), (
            f"data/criteria.json 评分项 {sid} 字段 score_high={crit.get('score_high')} 与有效权重 {weight} 不一致"
        )
        assert crit.get("status") == "unknown", (
            f"data/criteria.json 评分项 {sid} 字段 status={crit.get('status')} 与期望 unknown 不一致"
        )
        assert str(s["name"]) in str(crit.get("rule_text") or ""), (
            f"data/criteria.json 评分项 {sid} 字段 rule_text 未登记评分项名称 {s['name']}: {crit.get('rule_text')}"
        )
        mapped = _mapped_chapter_ids(project, brief, s)
        assert crit.get("chapter_ids") == mapped, (
            f"data/criteria.json 评分项 {sid} 字段 chapter_ids={crit.get('chapter_ids')} 与实际块/responds_in 映射 {mapped} 不一致"
        )
        assert crit.get("chapter_id") == (mapped[0] if mapped else ""), (
            f"data/criteria.json 评分项 {sid} 字段 chapter_id={crit.get('chapter_id')} 与映射首章 {(mapped[0] if mapped else '')} 不一致"
        )
        assert crit.get("location_status") == ("located" if mapped else "unlocated"), (
            f"data/criteria.json 评分项 {sid} 字段 location_status={crit.get('location_status')} 与映射 {mapped} 不一致"
        )
    if variant == "a":
        expected_path = project / "data" / "flow-expected.json"
        if expected_path.is_file():
            expected = json.loads(expected_path.read_text(encoding="utf-8"))
            if expected.get("project_finish_date"):
                assert str(kn["finish_date"]) == str(expected["project_finish_date"]), (kn, expected)
            if expected.get("labor_peak") is not None:
                assert float(kn["labor_peak"]) == float(expected["labor_peak"]), (kn, expected)
    result: dict = {
        "synthetic": True, "draft": True, "formal_delivery": False,
        "key_numbers": kn,
        "scoring": [{"id": s["id"], "name": s["name"], "weight": s["weight"]} for s in scoring],
    }
    if build:
        doc_report = json.loads((project / "build" / "document" / "report.json").read_text(encoding="utf-8"))
        vis_report = json.loads((project / "build" / "visual" / "report.json").read_text(encoding="utf-8"))
        assert 12 <= doc_report["pages"] <= 20, f"A4 页数须 12–20，实际 {doc_report['pages']}"
        assert doc_report["page_size_pt"] == [595.28, 841.89], doc_report["page_size_pt"]
        assert 10 <= vis_report["pages"] <= 14, f"16:9 页数须 10–14，实际 {vis_report['pages']}"
        assert vis_report["pages"] == len(brief.get("pages", [])), "图册单页溢出或缺页"
        w, h = vis_report["page_size_pt"]
        assert abs(w - 960.0) < 1.0 and abs(h - 540.0) < 1.0, vis_report["page_size_pt"]
        block_index_file = _load_json_from(
            project / "build" / "document" / "block-page-index.json",
            "build/document/block-page-index.json",
        )
        assert block_index_file == doc_report.get("block_page_index"), (
            "build/document/report.json 字段 block_page_index 与 build/document/block-page-index.json 内容不一致"
        )
        result["document"] = {
            "pages": doc_report["pages"], "page_size_pt": doc_report["page_size_pt"],
            "text_chars": doc_report["text_chars"], "pdf": doc_report.get("pdf"),
            "page_index": doc_report.get("page_index"), "block_page_index": doc_report.get("block_page_index"),
            "blockers": doc_report.get("blockers"), "issues": doc_report.get("issues"),
            "typography_status": (doc_report.get("typography_checks") or {}).get("status"),
        }
        result["visual"] = {
            "pages": vis_report["pages"], "page_size_pt": vis_report["page_size_pt"],
            "text_chars": vis_report["text_chars"], "pdf": vis_report.get("pdf"),
            "page_index": vis_report.get("page_index"),
            "blockers": vis_report.get("blockers"), "issues": vis_report.get("issues"),
        }
        assert all(e.get("start_page") for e in doc_report.get("page_index", [])), doc_report.get("page_index")
        assert all(e.get("title_found") for e in vis_report.get("page_index", [])), vis_report.get("page_index")
    # 3) 管线产物：pipeline=True 缺失直接失败；存在时逐项比对（不得跳过）。
    artifact_rels = {
        "response_matrix": "analysis/response-matrix.json",
        "scoring_report": "review/scoring-report.json",
        "review_plan": "review/review-plan.json",
    }
    present = {name: (project / rel).is_file() for name, rel in artifact_rels.items()}
    if pipeline:
        for name, rel in artifact_rels.items():
            assert present[name], (
                f"管线产物缺失: {rel}（pipeline=True 须先跑 analyze/score/review 再校验）"
            )
    matrix_data = (
        _verify_response_matrix(project, scoring) if present["response_matrix"] else None
    )
    if present["scoring_report"]:
        _verify_scoring_report(project, scoring, criteria_by_id, rules)
    if present["review_plan"]:
        _verify_review_plan(project, matrix_data, present)
    result["pipeline_artifacts"] = {
        "required": bool(pipeline),
        "present": {rel: present[name] for name, rel in artifact_rels.items()},
    }
    if matrix_data is not None:
        result["matrix"] = {
            "blockers": (matrix_data.get("summary") or {}).get("blockers"),
            "page_index_available": (matrix_data.get("summary") or {}).get("page_index_available"),
        }
    return result


def write_content_blocks(project: Path, brief: dict, chapters: dict[str, str]) -> list[dict]:
    """把生成章节登记为 content_blocks，并按 brief.responds_in 关联评分项。

    只登记结构与响应位置，不把生成正文当已核实事实；status 固定 draft。
    """
    criteria = brief.get("scoring_items") or []
    blocks: list[dict] = []
    for index, name in enumerate(sorted(chapters), 1):
        text = chapters[name]
        match = re.search(r'#tb-block\("([^"]+)"\)', text)
        block_id = match.group(1) if match else f"ch{index}"
        criterion_ids = [
            str(item["id"]) for item in criteria
            if re.search(rf"第\s*{index}\s*章", str(item.get("responds_in") or ""))
        ]
        blocks.append({
            "block_id": block_id,
            "chapter": f"ch{index}",
            "criterion_ids": criterion_ids,
            "status": "draft",
            "output_location": f"chapters/{name}",
            "notes": "S06 合成草稿；数字由工作包/流水/劳动力编译结果注入，待专业审核",
        })
    (project / "data" / "content_blocks.json").write_text(
        json.dumps(blocks, ensure_ascii=False, indent=2), encoding="utf-8")
    return blocks


def _mapped_chapter_ids(project: Path, brief: dict, item: dict) -> list[str]:
    """按实际映射求评分项所在章节（不按评分项枚举序号猜测）。

    来源按可信度级联（与正文生成一致，避免多来源口径不一时混杂）：
    1. 已生成的 data/content_blocks.json 中 criterion_ids 关联块的 chapter
       （write_content_blocks 按 responds_in 生成的实际块关系）；
    2. scoring_item.responds_in 中的“第N章”（N 按 brief.chapters 顺序定位）；
    3. brief.chapters[].scoring_ids 显式登记（仅前两者均无映射时兜底）。
    返回按 brief 章节顺序排列的章节 id（去重）；无任何来源时为空列表。
    """
    criterion_id = str(item.get("id") or "")
    ordered: list[str] = []
    for chapter in brief.get("chapters") or []:
        cid = chapter.get("id")
        if cid and str(cid) not in ordered:
            ordered.append(str(cid))

    def by_chapter_number(number: int) -> str | None:
        if 1 <= number <= len(ordered):
            return ordered[number - 1]
        return None

    def ordered_unique(values: list[str]) -> list[str]:
        result = [cid for cid in ordered if cid in values]
        result.extend(value for value in values if value not in result)
        return result

    # 1) 实际内容块关系。
    from_blocks: list[str] = []
    blocks_path = project / "data" / "content_blocks.json"
    if criterion_id and blocks_path.is_file():
        try:
            raw = json.loads(blocks_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = None
        blocks = raw.get("items") if isinstance(raw, dict) else raw
        if isinstance(blocks, list):
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                if criterion_id not in {str(s) for s in (block.get("criterion_ids") or [])}:
                    continue
                chapter_value = str(block.get("chapter") or "")
                if chapter_value in ordered:
                    translated = chapter_value
                else:
                    match = re.fullmatch(r"ch(\d+)", chapter_value) or re.search(
                        r"第\s*(\d+)\s*章", chapter_value
                    )
                    by_number = by_chapter_number(int(match.group(1))) if match else None
                    translated = by_number or chapter_value
                if translated and translated not in from_blocks:
                    from_blocks.append(translated)
    if from_blocks:
        return ordered_unique(from_blocks)

    # 2) responds_in 声明的章节。
    from_responds: list[str] = []
    for match in re.finditer(r"第\s*(\d+)\s*章", str(item.get("responds_in") or "")):
        value = by_chapter_number(int(match.group(1)))
        if value and value not in from_responds:
            from_responds.append(value)
    if from_responds:
        return ordered_unique(from_responds)

    # 3) brief 章节 scoring_ids 显式登记。
    from_chapters = [
        str(chapter.get("id"))
        for chapter in brief.get("chapters") or []
        if chapter.get("id")
        and criterion_id in {str(s) for s in (chapter.get("scoring_ids") or [])}
    ]
    return ordered_unique(from_chapters)


def write_scoring_inputs(
    project: Path, brief: dict, scoring_items: list[dict] | None = None
) -> dict:
    """把评分项写成未知区间自评，供 score/review/draft 使用。

    scoring_items 缺省时用 brief.scoring_items；run_slice 传入
    effective_scoring 结果（S14 R05），使 b 变参权重覆盖后的有效权重
    与正文/图册一致。不使用虚构自评分：每项 score_low=0、score_high=权重、
    status=unknown，score 报告只能给出保守下界 0 / 乐观上界 100 / 确定值 0，
    避免把合成自评当真实评委得分。chapter_id 由 _mapped_chapter_ids 按
    实际块/章节映射确定（多章时取第一个并完整登记 chapter_ids）；无法
    映射时置空并标记 location_status=unlocated，禁止按评分序号猜章节（R06）。
    """
    items = scoring_items if scoring_items is not None else brief.get("scoring_items") or []
    if not items:
        raise ValueError("content-brief 缺少 scoring_items，无法生成评分输入")
    criteria = []
    for item in items:
        weight = float(item["weight"])
        chapter_ids = _mapped_chapter_ids(project, brief, item)
        criteria.append({
            "criterion_id": str(item["id"]),
            "rule_text": f"{item['name']}（合成草稿，未知区间，待真实评审）",
            "max_score": weight,
            "kind": "subjective",
            "score_low": 0,
            "score_high": weight,
            "status": "unknown",
            "chapter_id": chapter_ids[0] if chapter_ids else "",
            "chapter_ids": chapter_ids,
            "responds_in": str(item.get("responds_in") or ""),
            "location_status": "located" if chapter_ids else "unlocated",
            "evidence_ids": [],
        })
    (project / "data" / "criteria.json").write_text(
        json.dumps(criteria, ensure_ascii=False, indent=2), encoding="utf-8")
    (project / "data" / "scoring_rules.json").write_text(
        json.dumps({
            "declared_total": sum(c["max_score"] for c in criteria),
            "precision": 2,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"criteria_count": len(criteria), "declared_total": sum(c["max_score"] for c in criteria)}


def run_pipeline(project: Path) -> dict:
    """review → score → review → export --draft，返回真实产物摘要。"""
    from tenderblueprint.cli import main as cli_main

    steps = [
        ["analyze", "--project", str(project)],
        ["score", "--project", str(project)],
        ["review", "--project", str(project)],
        ["export", "--project", str(project), "--draft"],
    ]
    codes = []
    for step in steps:
        buf = io.StringIO()
        with redirect_stdout(buf):
            if step[0] == "export":
                from tenderblueprint.quality.export import export_project
                export_project(project, include_visual=True, draft=True)
                code = 0
            else:
                code = cli_main(step)
        codes.append({"step": step[0], "exit": code})
        if code != 0:
            raise RuntimeError(f"pipeline 步骤失败: {step} exit={code}\n{buf.getvalue()[-1000:]}")
    manifest_path = project / "deliverables" / "draft" / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("draft manifest 未生成")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    scoring = json.loads((project / "review" / "scoring-report.json").read_text(encoding="utf-8"))
    review = json.loads((project / "review" / "review-plan.json").read_text(encoding="utf-8"))
    prescreen = json.loads((project / "review" / "machine-prescreen.json").read_text(encoding="utf-8"))
    return {
        "steps": codes,
        "draft_manifest": str(manifest_path),
        "files": manifest.get("files"),
        "draft": manifest.get("draft"),
        "scoring": {
            "criteria_count": scoring.get("criteria_count"),
            "total_max": scoring.get("total_max"),
            "certain_score": scoring.get("certain_score"),
            "conservative_low": scoring.get("conservative_low"),
            "optimistic_high": scoring.get("optimistic_high"),
            "coverage": scoring.get("coverage"),
        },
        "review": {
            "blockers": review.get("blockers"),
            "machine_prescreen": (review.get("machine_prescreen") or {}).get("summary"),
        },
        "machine_prescreen": {
            "status": prescreen.get("summary", {}).get("status"),
            "scope": prescreen.get("scope"),
        },
    }


def _run_slice_build(case: str, variant: str, project_dir: Path, build: bool = True, pipeline: bool = False, final_dest: Path | None = None) -> dict:
    """在给定项目目录内完成物化/编译/校验并写 summary.json（由 run_slice 暂存发布）。

    ``project_dir`` 是暂存目录（文件实际写入处）；``final_dest`` 是发布
    后的最终目标路径，只用于生成摘要中的绝对路径字段——摘要在发布前
    按最终路径写进暂存，发布后不做字符串改写（S22d P2-3）。
    """
    if case not in CASES:
        raise ValueError(f"未知案例 {case!r}，须为 {CASES}")
    case_dir = ROOT / "examples" / case
    brief = json.loads((case_dir / "content-brief.json").read_text(encoding="utf-8"))
    assert brief.get("case_id") == case and brief.get("synthetic") is True
    bid_mode = brief.get("bid_mode", "bright")
    assert bid_mode in ("bright", "anonymous"), f"content-brief bid_mode 非法: {bid_mode!r}"
    payload = json.loads((case_dir / "input.json").read_text(encoding="utf-8"))
    if variant == "b":
        payload = apply_variant_ops(payload, brief.get("variants", {}).get("b", {}).get("payload_ops", []))
    scoring = effective_scoring(brief, variant)

    project = materialize(case, project_dir)
    # 变体 payload 写入项目内物化输入（哈希与编译输入一致）；a 变体与源 input 一致
    (project / "data" / "flow-input.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    result = write_work_package_plans(
        project, payload, input_path=project / "data" / "flow-input.json")
    assert result["status"] == "ok", result.get("issues")
    docs = load_compiler_docs(project)

    chapters = render_chapters(brief, docs, variant, scoring)
    pages = render_pages(brief, docs, variant, scoring)
    (project / "chapters").mkdir(parents=True, exist_ok=True)
    (project / "pages").mkdir(parents=True, exist_ok=True)
    for name, text in chapters.items():
        (project / "chapters" / name).write_text(text, encoding="utf-8", newline="\n")
    for name, text in pages.items():
        (project / "pages" / name).write_text(text, encoding="utf-8", newline="\n")
    content_blocks = write_content_blocks(project, brief, chapters)

    doc_config = {
        "title": brief.get("title", case),
        "subtitle": brief.get("subtitle", ""),
        "tenderer": "",
        "date": brief.get("date_label", ""),
        "bid_mode": bid_mode,
        "style_profile": "traditional",
        "strict_format": True,
        "font_body": "SimSun",
        "font_heading": "SimHei",
        "font_size_pt": 10.5,
        "line_spacing_mode": "word_multiple",
        "line_spacing_multiple": 1.25,
        "first_line_indent_em": 2,
        "margin_x_cm": 2.5,
        "margin_y_cm": 2.5,
        "allow_cover": True,
        "allow_toc": True,
        "max_heading_level": 6,
        "chapters": [
            {"id": c["id"], "title": c["title"], "path": f"chapters/{name}"}
            for c, name in zip(brief.get("chapters", []), sorted(chapters))
        ],
    }
    vis_config = {
        "title": brief.get("title", case),
        "subtitle": brief.get("subtitle", ""),
        "theme": "engineering",
        "bid_mode": bid_mode,
        "width_cm": 33.867,
        "height_cm": 19.05,
        "margin_cm": 1.2,
        "font_family": "Source Han Sans",
        "font_size_pt": 10,
        "page_numbering": True,
        "pages": [
            {"id": p["id"], "title": p["title"], "path": f"pages/{name}"}
            for p, name in zip(brief.get("pages", []), sorted(pages))
        ],
    }
    (project / "data" / "document_config.json").write_text(
        json.dumps(doc_config, ensure_ascii=False, indent=2), encoding="utf-8")
    (project / "data" / "visual_config.json").write_text(
        json.dumps(vis_config, ensure_ascii=False, indent=2), encoding="utf-8")
    # R05：评分输入必须用变参覆盖后的有效权重，与正文/图册一致。
    scoring_inputs = write_scoring_inputs(project, brief, scoring)

    if build:
        build_document(project)
        build_visual(project)

    # R05：verify 的矩阵/评分/复核比对需要管线产物，故 pipeline 模式先跑
    # analyze/score/review/export 再校验；失败不跳过、不后置到校验之后。
    pipeline_result = None
    if pipeline:
        if not build:
            raise ValueError("--pipeline 需要 build（不能与 --no-build 同用）")
        pipeline_result = run_pipeline(project)

    summary = verify(project, brief, docs, variant, scoring, build, pipeline=pipeline)
    # 最终摘要路径一律按发布后的目标生成（发布前写进暂存，不事后改字串）。
    published_project = (
        final_dest.expanduser().resolve() if final_dest is not None else project
    )
    summary.update({
        "case": case, "variant": variant, "bid_mode": bid_mode, "project": str(published_project),
        "brief": "data/content-brief.json",
        "scoring_inputs": scoring_inputs,
        "content_blocks": len(content_blocks),
        "four_piece": ["analysis/work-packages.json", "plans/flow.json", "plans/handover.json", "plans/labor.json"],
        "formal_export": "not_run（合成草稿，无人工逐页视觉签认，不冒充正式交付）",
    })
    if pipeline_result is not None:
        # 管线在暂存内执行，其返回的清单绝对路径按最终目标重新生成。
        pipeline_result = dict(pipeline_result)
        pipeline_result["draft_manifest"] = str(
            published_project / "deliverables" / "draft" / "manifest.json"
        )
        summary["pipeline"] = pipeline_result
    atomic_write_json(project / "summary.json", summary)
    return summary


def run_slice(case: str, variant: str, project_dir: Path, build: bool = True, pipeline: bool = False) -> dict:
    """暂存构建后原子发布：失败保留目标处上一个成功版本（S22a/S22d）。

    在目标同级目录建暂存目录完成 _run_slice_build（摘要在此按最终
    目标路径生成并原子写入暂存）；构建失败时经守卫清理半成品暂存
    并上抛，目标原样保留。发布经 _publish_staging 同目录备份+交换：
    发布失败恢复旧版且保留暂存副本（不得在此清理暂存——那会把新版
    唯一副本删掉），上抛失败由调用方查看暂存现场或重试。
    """
    if case not in CASES:
        raise ValueError(f"未知案例 {case!r}，须为 {CASES}")
    case_dir = (ROOT / "examples" / case).resolve()
    dest = Path(project_dir).expanduser().resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = dest.parent / f".{dest.name}.staging-{uuid.uuid4().hex[:12]}"
    try:
        summary = _run_slice_build(
            case, variant, staging, build=build, pipeline=pipeline, final_dest=dest
        )
    except BaseException:
        _discard_staging(staging, case_dir)
        raise
    # 发布失败不再清理暂存：_publish_staging 已恢复旧版，暂存是新版
    # 唯一副本，保留它供检查/重试（构建失败的半成品此前已在上分支清理）。
    _publish_staging(staging, dest, case_dir)
    return summary


def main_entry(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="S06 数据驱动双模式正文切片（合成草稿）")
    parser.add_argument("--case", default="flow-hvac", choices=list(CASES))
    parser.add_argument("--variant", default="a", choices=["a", "b"])
    parser.add_argument("--project-dir", default=None,
                        help="物化项目目录（缺省 .research-cache/content-slice/<case>-<variant>/project）")
    parser.add_argument("--no-build", action="store_true", help="只物化并生成 typ 源，不编译 PDF")
    parser.add_argument("--pipeline", action="store_true",
                        help="构建后继续 analyze/score/review/export --draft，输出完整草稿包")
    args = parser.parse_args(argv)
    dest = Path(args.project_dir) if args.project_dir else (
        DEFAULT_DEST_BASE / f"{args.case}-{args.variant}" / "project")
    summary = run_slice(args.case, args.variant, dest, build=not args.no_build, pipeline=args.pipeline)
    doc = summary.get("document") or {}
    vis = summary.get("visual") or {}
    out = {
        "case": summary["case"], "variant": summary["variant"],
        "project": summary["project"],
        "document_pages": doc.get("pages"), "visual_pages": vis.get("pages"),
        "finish_date": summary["key_numbers"]["finish_date"],
        "labor_peak": summary["key_numbers"]["labor_peak"],
        "summary": str(Path(summary["project"]) / "summary.json"),
    }
    if summary.get("pipeline"):
        out["pipeline"] = summary["pipeline"]
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main_entry())
