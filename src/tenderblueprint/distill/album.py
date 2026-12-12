"""S24 图册编排：同一模块工作区 + 同一项目条件 → 16:9 图册工程。

职责（ADR-0046）：从 S23 模块工作区（``expected/`` 的 ``meta.json`` +
``body.md`` + ``visual.json``）按项目条件 ``select_modules`` 选材，
``bind_parameters`` 绑定当前项目参数，再按块角色与模块主题规划页面
（封面/目录/章节/工序拆解/节点检查/指标/整页大图），渲染为可仓外
编译的 Typst 工程（``main.typ``＋模板逐字副本＋``pages/*.typ``＋
``assets/*.svg``＋``album-report.json``/``README.md``）。纯 Python API，
无新增 CLI；页面渲染在 ``typesetting.album``，模板签名不变。

条件分支互斥（fail-closed）：互斥模块对（``mutually_exclusive_with``
声明）的 ``requires`` 同时被项目条件满足 → ``condition_conflict``
直接报错并报告冲突模块与条件，绝不把两种做法拼到同一页/同一做法；
``select_modules`` 的冲突对、两分支同时被选同样阻断。

缺图与超限诊断：节点大样等已核实工程图未取得时逐项登记视图、图位、
标注与影响页（``missing_figures``），页面只放文字步骤并注明缺图，
不以示意冒充已核实工程图；长标题、超量文字、表格过高、图幅不适配
在写入前校验并定位页码/组件/原因（``page_over_limit``），显式拆页
（``on_overflow="split"``）只对可分页的表/清单/工序生效，单块过长、
标题过长与图幅不适配仍报错，禁止静默裁图、缩字或意外增页。

与文字型共用数据：选材、绑定与去重与文字型同调 ``select_modules`` /
``bind_parameters``；同一 ``block_id`` 的绑定正文在两模式只完整呈现
一次（重复正文按来源数多的模块为归属）；进度横道与平面示意由同一
合成项目数据生成，图册整页展示，文字型可用
``typesetting.album.render_document_figure_snippet`` 文内引用同一资产。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from ..graphics.schedule import gantt_svg
from ..planning.cpm import Activity, CPMError, Dependency, compute_cpm
from ..resources import resource_root
from ..typesetting.album import render_main_typ, render_page_typ, slugify
from .modules import (
    ModuleDistillError,
    bind_parameters,
    parse_body_markdown,
    select_modules,
)

# ---------------------------------------------------------------------------
# 超限上限（ADR-0046）：按 16:9 页面内容区（约 31.4cm×16.6cm）估算，
# 超限必须显式报错或拆页，不得缩字、裁图或静默增页。
# ---------------------------------------------------------------------------
TITLE_MAX_CHARS = 24
PROCESS_MAX_STEPS = 5
CHECKLIST_MAX_ITEMS = 6
CHECKLIST_MAX_CHARS = 1200
TABLE_MAX_ROWS = 6
TABLE_CELL_MAX_CHARS = 180
BLOCK_MAX_CHARS = 240
FIGURE_ASPECT_MIN = 1.2
FIGURE_ASPECT_MAX = 4.5
FIGURE_SLOT_ASPECT = 2.33  # 整页大图内容区宽高比（约 31.4cm / 13.5cm）

# 合成招标甲/乙（与 S23 试点同一口径，手写常量；不读真实资料）。
SYNTHETIC_TENDER_A: dict = {
    "tender_id": "synthetic-tender-a",
    "synthetic": True,
    "title": "合成招标甲屋面防水图册",
    "subtitle": "工序、节点检查与成品保护（合成试点图册）",
    "chapter_title": "屋面防水施工方法",
    "date_label": "2026年12月（合成）",
    "conditions": ["涉及屋面防水", "材料体系为卷材", "存在后续交叉作业", "要求成品保护"],
    "parameters": {"zone": "合成招标甲主楼区域"},
}
SYNTHETIC_TENDER_B: dict = {
    "tender_id": "synthetic-tender-b",
    "synthetic": True,
    "title": "合成招标乙屋面防水图册",
    "subtitle": "涂料涂膜、节点检查与雨季响应（合成试点图册）",
    "chapter_title": "屋面防水施工方法",
    "date_label": "2026年12月（合成）",
    "conditions": ["涉及屋面防水", "材料体系为涂料", "雨季施工条件"],
    "parameters": {
        "zone": "合成招标乙裙房屋面区域",
        "material_spec": "合成涂料规格（招标乙给定）",
    },
}

# 合成进度活动（整数工作日，链式逻辑；手算总工期见 build_schedule_report）。
SYNTHETIC_SITE_ZONES: list[dict] = [
    {"id": "ZONE-A", "label": "A 区 · 基层与节点作业面"},
    {"id": "ZONE-B", "label": "B 区 · 防水施工面"},
    {"id": "YARD", "label": "材料堆放（示意）"},
    {"id": "PROTECT", "label": "成品保护区（示意）"},
]
SITE_PENDING_ITEMS = ["场地边界尺寸与坐标系", "各分区尺寸与站位", "运输路线宽度与转弯半径"]


class AlbumError(RuntimeError):
    """图册编排错误，``code`` 为稳定机器码（如 ``condition_conflict``）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def synthetic_project(which: str) -> dict:
    """返回合成项目定义深拷贝（``"a"``/``"b"``，对应招标甲/乙）。"""
    import copy

    if which == "a":
        return copy.deepcopy(SYNTHETIC_TENDER_A)
    if which == "b":
        return copy.deepcopy(SYNTHETIC_TENDER_B)
    raise AlbumError("project_unknown", f"未知合成项目: {which!r}（仅 a/b）", {"which": which})


# ---------------------------------------------------------------------------
# 工作区加载
# ---------------------------------------------------------------------------


def load_module_workspace(workspace_dir: Path | str) -> dict:
    """加载模块工作区（``modules/<id>/{meta,body}.json|md`` ＋目录序）。

    返回 ``{modules, texts_by_module, catalog, workspace_dir}``；块集合
    与 ``meta.blocks`` 不一致、目录损坏时显式报错，不静默补齐。
    """
    root = Path(workspace_dir).expanduser().resolve()
    modules_dir = root / "modules"
    if not modules_dir.is_dir():
        raise AlbumError("workspace_missing", f"模块工作区缺少 modules/ 目录: {root.name}", {})
    catalog = None
    catalog_order: list[str] = []
    catalog_path = root / "catalog.json"
    if catalog_path.is_file():
        try:
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise AlbumError("workspace_invalid", f"catalog.json 解析失败: {exc}", {}) from exc
        catalog_order = [str(m.get("module_id")) for m in catalog.get("modules") or []]
    by_id: dict[str, dict] = {}
    texts_by_module: dict[str, dict[str, str]] = {}
    for module_dir in sorted(p for p in modules_dir.iterdir() if p.is_dir()):
        meta_path = module_dir / "meta.json"
        body_path = module_dir / "body.md"
        if not meta_path.is_file() or not body_path.is_file():
            raise AlbumError(
                "workspace_invalid",
                f"模块目录缺少 meta.json/body.md: {module_dir.name}",
                {"module_id": module_dir.name},
            )
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise AlbumError("workspace_invalid", f"meta.json 解析失败: {exc}", {"module_id": module_dir.name}) from exc
        try:
            texts = parse_body_markdown(body_path.read_text(encoding="utf-8"))
        except ModuleDistillError as exc:
            raise AlbumError(exc.code, str(exc), exc.details) from exc
        meta_ids = [str(b.get("id")) for b in meta.get("blocks") or []]
        if set(texts) != set(meta_ids):
            raise AlbumError(
                "workspace_invalid",
                f"模块 {meta.get('module_id')} body.md 块集合与 meta.blocks 不一致",
                {"module_id": meta.get("module_id"), "body": sorted(texts), "meta": meta_ids},
            )
        by_id[str(meta.get("module_id"))] = meta
        texts_by_module[str(meta.get("module_id"))] = texts
    ordered = [by_id[mid] for mid in catalog_order if mid in by_id]
    ordered += [by_id[mid] for mid in sorted(by_id) if mid not in catalog_order]
    if not ordered:
        raise AlbumError("workspace_missing", "模块工作区无任何模块", {})
    return {
        "modules": ordered,
        "texts_by_module": texts_by_module,
        "catalog": catalog,
        "workspace_dir": root,
    }


# ---------------------------------------------------------------------------
# 进度（CPM → 横道图）与平面示意：同一合成数据供两模式共用
# ---------------------------------------------------------------------------


def synthetic_schedule_activities(method_name: str = "卷材铺贴施工") -> list[dict]:
    """合成活动表（链式 FS，整数工作日）：基层→节点→防水施工→检查→保护→移交。"""
    return [
        {"id": "A1", "name": "基层检查", "duration": 2, "predecessors": []},
        {"id": "A2", "name": "节点处理", "duration": 1, "predecessors": [{"id": "A1", "type": "FS", "lag_days": 0}]},
        {"id": "A3", "name": method_name, "duration": 3, "predecessors": [{"id": "A2", "type": "FS", "lag_days": 0}]},
        {"id": "A4", "name": "检查与修补", "duration": 1, "predecessors": [{"id": "A3", "type": "FS", "lag_days": 0}]},
        {"id": "A5", "name": "成品保护", "duration": 1, "predecessors": [{"id": "A4", "type": "FS", "lag_days": 0}]},
        {"id": "A6", "name": "交接移交", "duration": 0, "predecessors": [{"id": "A5", "type": "FS", "lag_days": 0}]},
    ]


def build_schedule_report(activities: list[dict] | None = None) -> dict:
    """合成活动表 → CPM 报告 ＋ 横道 SVG（复用 ``planning.cpm``/``graphics.schedule``）。

    手算金标准（链式 2+1+3+1+1+0）：总工期 8 工作日，A1–A6 均关键。
    SVG 页脚的既有「plans/schedule.json」来源字样替换为本图真实来源，
    条块几何不变；横轴单位与日期口径在图注中写明（无日历映射）。
    """
    items = activities if activities is not None else synthetic_schedule_activities()
    acts: list[Activity] = []
    for item in items:
        deps = tuple(
            Dependency(predecessor_id=str(d.get("id")), type=str(d.get("type") or "FS"), lag=int(d.get("lag_days") or 0))
            for d in item.get("predecessors") or []
        )
        try:
            acts.append(
                Activity(
                    id=str(item.get("id")),
                    duration=int(item.get("duration_days", item.get("duration", 0))),
                    name=str(item.get("name") or ""),
                    predecessors=deps,
                    milestone=bool(item.get("milestone")) or int(item.get("duration_days", item.get("duration", 0))) == 0 and str(item.get("id")) == "A6",
                )
            )
        except CPMError as exc:
            raise AlbumError(f"schedule_{exc.code}", str(exc), exc.details) from exc
    try:
        result = compute_cpm(acts)
    except CPMError as exc:
        raise AlbumError(f"schedule_{exc.code}", str(exc), exc.details) from exc
    pred_text = {
        str(it.get("id")): ";".join(
            f"{d.get('id')}:{d.get('type') or 'FS'}:{int(d.get('lag_days') or 0)}"
            for d in it.get("predecessors") or []
        )
        for it in items
    }
    rows = []
    for aid in sorted(result.activities):
        t = result.activities[aid]
        rows.append(
            {
                "id": aid,
                "name": t.name,
                "duration": t.duration,
                "es": t.es,
                "ef": t.ef,
                "ls": t.ls,
                "lf": t.lf,
                "total_float": t.total_float,
                "free_float": t.free_float,
                "critical": t.critical,
                "predecessors": pred_text.get(aid, ""),
            }
        )
    rows.sort(key=lambda r: (r["es"], r["id"]))
    report = {
        "project_duration_workdays": result.project_duration,
        "activities": rows,
        "critical_activities": list(result.critical_activities),
        "source": "合成活动表经 CPM 计算（planning.cpm.compute_cpm）",
        "unit": "工作日",
        "date_basis": "整数工作日索引，无日历日期映射（合成基准，与图册整页、文字型文内引用同一数据）",
    }
    try:
        svg = gantt_svg(report)
    except (KeyError, TypeError, ValueError) as exc:
        raise AlbumError("schedule_svg_failed", f"横道图生成失败: {exc}", {}) from exc
    svg = svg.replace("数据源 plans/schedule.json", "数据源：合成活动表经 CPM 计算")
    caption = (
        f"图 7-1　进度横道图（合成项目）；数据来源：{report['source']}，"
        f"总工期 {result.project_duration} 工作日；横轴单位：工作日；"
        f"{report['date_basis']}"
    )
    return {"report": report, "svg": svg, "caption": caption, "figure_id": "FIG-SCHED"}


def build_site_schematic_svg(zones: list[dict] | None = None) -> str:
    """合成项目分区 → 平面示意 SVG（只示意，尺寸/站位待核，不冒充施工图）。"""
    items = zones if zones is not None else SYNTHETIC_SITE_ZONES
    labels = [str(z.get("label") or z.get("id") or "") for z in items]

    def _label(index: int, fallback: str) -> str:
        return xml_escape(labels[index] if index < len(labels) and labels[index] else fallback)

    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 440" '
        'font-family="Source Han Sans, Noto Sans SC, SimHei, sans-serif">',
        '<rect x="0" y="0" width="1200" height="440" fill="#F4F6F8"/>',
        '<rect x="30" y="30" width="1140" height="310" fill="#FFFFFF" stroke="#12304A" stroke-width="4"/>',
        f'<rect x="60" y="60" width="330" height="240" fill="#EEF4FA" stroke="#12304A" stroke-width="3"/>'
        f'<text x="225" y="175" text-anchor="middle" font-size="26" fill="#12304A">{_label(0, "A 区")}</text>',
        f'<rect x="420" y="60" width="330" height="240" fill="#EEF4FA" stroke="#12304A" stroke-width="3"/>'
        f'<text x="585" y="175" text-anchor="middle" font-size="26" fill="#12304A">{_label(1, "B 区")}</text>',
        f'<rect x="780" y="60" width="360" height="110" fill="#FDF1E7" stroke="#C25B3A" stroke-width="3"/>'
        f'<text x="960" y="120" text-anchor="middle" font-size="24" fill="#7A3E12">{_label(2, "材料堆放")}</text>',
        f'<rect x="780" y="190" width="360" height="110" fill="#F1F6F2" stroke="#1F3D2E" stroke-width="3"/>'
        f'<text x="960" y="250" text-anchor="middle" font-size="24" fill="#1F3D2E">{_label(3, "成品保护区")}</text>',
        '<rect x="60" y="312" width="1080" height="14" fill="#D9E4EE"/>'
        '<text x="600" y="352" text-anchor="middle" font-size="20" fill="#5B6B7C">运输通道（走向示意）</text>',
        '<text x="600" y="382" text-anchor="middle" font-size="20" fill="#12304A">施工平面示意（非施工图）</text>',
        '<text x="600" y="406" text-anchor="middle" font-size="16" fill="#8FA6BA">'
        "合成示意图 · 不按比例 · 尺寸、坐标及站位待核实 · 数据来源：合成项目分区数据</text>",
        "</svg>",
    ]
    return "\n".join(parts)


def diagnose_figure_aspect(svg_text: str, *, page_id: str = "", component: str = "tb-bigimage") -> dict | None:
    """图幅适配诊断：解析 SVG viewBox/宽高与图位槽宽高比比对（超限给页/组件/原因）。"""
    match = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg_text)
    if not match:
        match = re.search(r'<svg[^>]*width="([\d.]+)"[^>]*height="([\d.]+)"', svg_text)
    if not match:
        return {
            "code": "figure_size_unknown",
            "page_id": page_id,
            "component": component,
            "reason": "无法解析 SVG 尺寸（缺 viewBox/宽高），图幅适配未验证",
        }
    width, height = float(match.group(1)), float(match.group(2))
    if height <= 0:
        return {
            "code": "figure_aspect_mismatch",
            "page_id": page_id,
            "component": component,
            "reason": f"SVG 高度不合法: {width}x{height}",
        }
    aspect = width / height
    if aspect < FIGURE_ASPECT_MIN or aspect > FIGURE_ASPECT_MAX:
        return {
            "code": "figure_aspect_mismatch",
            "page_id": page_id,
            "component": component,
            "reason": (
                f"图幅宽高比 {aspect:.2f} 超出整页槽位范围 "
                f"[{FIGURE_ASPECT_MIN}, {FIGURE_ASPECT_MAX}]（槽位约 {FIGURE_SLOT_ASPECT}），"
                "不得拉伸或裁边，须改图或换版"
            ),
            "aspect": round(aspect, 3),
        }
    return None


# ---------------------------------------------------------------------------
# 条件冲突（fail-closed）、绑定与去重
# ---------------------------------------------------------------------------


def _requires_satisfied(module: dict, conditions: set[str]) -> bool:
    return all(str(r) in conditions for r in module.get("requires") or [])


def _mutex_pairs(modules: list[dict]) -> list[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for module in modules:
        mid = str(module.get("module_id"))
        for other in module.get("mutually_exclusive_with") or []:
            other_id = str(other)
            if other_id != mid:
                pairs.add(tuple(sorted((mid, other_id))))
    return sorted(pairs)


def _check_condition_conflicts(modules: list[dict], conditions, selection: dict) -> None:
    """互斥条件同时命中 → fail-closed（ADR-0046），报告冲突模块与条件。"""
    if selection.get("conflicts"):
        raise AlbumError(
            "condition_conflict",
            f"选材冲突 fail-closed，拒绝组稿: {selection['conflicts']}",
            {"conflicts": selection["conflicts"]},
        )
    cond_set = {str(c) for c in conditions}
    by_id = {str(m.get("module_id")): m for m in modules}
    found: list[dict] = []
    for left_id, right_id in _mutex_pairs(modules):
        left, right = by_id.get(left_id), by_id.get(right_id)
        if left is None or right is None:
            continue
        if _requires_satisfied(left, cond_set) and _requires_satisfied(right, cond_set):
            conflicting = sorted(
                {str(c) for c in (left.get("requires") or [])}
                | {str(c) for c in (right.get("requires") or [])}
            )
            found.append(
                {"modules": [left_id, right_id], "conflicting_conditions": conflicting}
            )
    selected = set(selection.get("selected") or [])
    for left_id, right_id in _mutex_pairs(modules):
        if left_id in selected and right_id in selected and not any(
            f["modules"] == [left_id, right_id] for f in found
        ):
            found.append({"modules": [left_id, right_id], "conflicting_conditions": sorted(cond_set)})
    if found:
        raise AlbumError(
            "condition_conflict",
            "互斥条件同时命中，fail-closed 拒绝组稿（不得拼成同一页/同一做法）: "
            + "; ".join(f"{c['modules'][0]} × {c['modules'][1]}" for c in found),
            {"conflicts": found},
        )


def _bind_selected(modules: list[dict], texts_by_module: dict, selected_ids: list[str], values: dict) -> tuple[dict, list[dict]]:
    """逐模块绑定参数（与文字型同调 ``bind_parameters``），汇总待核项。"""
    by_id = {str(m.get("module_id")): m for m in modules}
    bound_all: dict[str, dict[str, str]] = {}
    pending: list[dict] = []
    seen_pending: set[str] = set()
    for mid in selected_ids:
        try:
            bound = bind_parameters(by_id[mid], texts_by_module.get(mid, {}), values)
        except ModuleDistillError as exc:
            raise AlbumError(exc.code, str(exc), exc.details) from exc
        bound_all[mid] = dict(bound["texts"])
        for item in bound.get("pending") or []:
            key = str(item.get("key"))
            entry = dict(item)
            entry["module_id"] = mid
            if key in seen_pending:
                # 同键多模块待核：合并受影响块，不重复登记
                for existing in pending:
                    if str(existing.get("key")) == key:
                        blocks = list(existing.get("blocks") or [])
                        for b in entry.get("blocks") or []:
                            if b not in blocks:
                                blocks.append(b)
                        existing["blocks"] = blocks
                        break
                continue
            seen_pending.add(key)
            pending.append(entry)
    return bound_all, pending


def _dedupe_owned(modules: list[dict], selected_ids: list[str], bound_all: dict) -> tuple[set[tuple[str, str]], list[dict]]:
    """重复正文只完整呈现一次：归属来源数最多者（同数取目录序后者）。

    与文字型同口径示例：成品保护句在屋面/成品保护两模块重复时，
    成品保护块来源合并两源（2 源）多于屋面块（1 源），归成品保护。
    """
    by_id = {str(m.get("module_id")): m for m in modules}
    catalog_index = {str(m.get("module_id")): i for i, m in enumerate(modules)}
    owners: dict[str, tuple[str, str, int, int]] = {}
    suppressed: dict[tuple[str, str], dict] = {}
    for mid in selected_ids:
        module = by_id[mid]
        blocks = {str(b.get("id")): b for b in module.get("blocks") or []}
        for bid, text in (bound_all.get(mid) or {}).items():
            key = " ".join(str(text).split())
            if not key:
                continue
            source_count = len((blocks.get(bid) or {}).get("sources") or [])
            candidate = (source_count, catalog_index.get(mid, 0))
            existing = owners.get(key)
            if existing is None:
                owners[key] = (mid, bid, source_count, catalog_index.get(mid, 0))
            elif candidate >= (existing[2], existing[3]) and (mid, bid) != (existing[0], existing[1]):
                suppressed[(existing[0], existing[1])] = {
                    "module_id": existing[0],
                    "block_id": existing[1],
                    "owner_module_id": mid,
                    "owner_block_id": bid,
                }
                owners[key] = (mid, bid, source_count, catalog_index.get(mid, 0))
            elif (mid, bid) != (existing[0], existing[1]):
                suppressed[(mid, bid)] = {
                    "module_id": mid,
                    "block_id": bid,
                    "owner_module_id": existing[0],
                    "owner_block_id": existing[1],
                }
    owned = {(mid, bid) for mid, bid, _, _ in owners.values()}
    deduped = [
        {**v, "reason": "相同正文只完整呈现一次（与文字型同一去重口径），非归属块以归属页交叉引用"}
        for v in suppressed.values()
        if (v["module_id"], v["block_id"]) not in owned
    ]
    return owned, deduped


# ---------------------------------------------------------------------------
# 块角色、步骤标签与通病表解析
# ---------------------------------------------------------------------------

_STEP_LABEL_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("记录提示",), "记录提示"),
    (("基层检查", "基层的平整度"), "基层检查"),
    (("节点", "封边"), "节点处理检查"),
    (("涂膜", "涂布"), "涂膜涂布施工"),
    (("固化", "针孔"), "固化后检查"),
    (("屋面防水层采用",), "防水层施工"),
    (("交接", "移交"), "交接检查"),
    (("归档",), "记录归档"),
    (("保护层", "禁止踩踏"), "成品保护"),
    (("覆盖", "封闭隔离"), "覆盖封闭保护"),
    (("巡查", "损伤"), "巡查与损伤处置"),
    (("损伤修复",), "损伤修复复查"),
    (("缺陷范围局限",), "局部修补条件"),
    (("缺陷范围较大",), "返工重做条件"),
    (("复验时",), "复验检查"),
    (("局部修补",), "局部修补"),
    (("返工重做",), "返工重做"),
)


def _step_label(text: str) -> str:
    """从块正文提取短步骤标签（与完整正文分工：标签在工序页，正文在检查页）。"""
    for needles, label in _STEP_LABEL_RULES:
        if all(n in text for n in needles):
            return label
    first = re.split(r"[，。；！？\n]", text.strip(), maxsplit=1)[0].strip()
    return first[:12] if first else "施工步骤"


def _block_role(text: str, module: dict) -> str:
    topics = [str(t) for t in module.get("topics") or []]
    if "记录提示" in text:
        return "record"
    if "归档" in text or "按作业面归档" in text:
        return "record"
    if "交接记录" in text:
        return "record"
    if "质量通病" in topics:
        return "defect"
    if "雨季" in " ".join(topics) or "季节" in " ".join(topics):
        return "weather"
    if "检查" in text or "复查" in text or "核对" in text:
        return "check"
    return "process"


def _parse_defect_row(text: str) -> list[str]:
    """通病句 → 表行（通病/发生部位/常见原因/预防/发现方法），解析失败整句保底。"""
    name_m = re.match(r"^(.*?)多发生在", text)
    if not name_m:
        first = re.split(r"[，。；]", text.strip(), maxsplit=1)[0].strip()[:14]
        return [first or "返修复验", "按发现方法记录部位", "—（通用要求）", "标识部位并记录检查方法与结果", text]
    name = name_m.group(1).strip()
    rest = text[name_m.end():]
    site_m = re.match(r"^(.*?)，常见原因是(.*?)；预防时(.*?)，发现方法为(.*?)。?$", rest, flags=re.S)
    if not site_m:
        return [name, rest.strip("。")[:40], "—", "按正文预防要求执行", text]
    site, cause, prevent, discover = (g.strip() for g in site_m.groups())
    return [name, site, cause, f"预防时{prevent}", f"发现方法为{discover.rstrip('。')}"]


def _branch_label(module: dict, parent: dict | None) -> str:
    topics = [str(t) for t in module.get("topics") or []]
    parent_topics = [str(t) for t in (parent or {}).get("topics") or []]
    diff = [t for t in topics if t not in parent_topics]
    if diff:
        return diff[0]
    return topics[-1] if topics else str(module.get("module_id") or "分支")


def _visual_block_order(module: dict, texts: dict[str, str]) -> list[str]:
    visual_blocks = [str(b) for b in (module.get("visual") or {}).get("blocks") or []]
    ordered = [b for b in visual_blocks if b in texts]
    ordered += [b for b in texts if b not in ordered]
    return ordered


def _owned_blocks(module: dict, bound_texts: dict[str, str], owned: set[tuple[str, str]]) -> list[tuple[str, str]]:
    mid = str(module.get("module_id"))
    return [
        (bid, bound_texts[bid])
        for bid in _visual_block_order(module, bound_texts)
        if (mid, bid) in owned
    ]


# ---------------------------------------------------------------------------
# 页面规划
# ---------------------------------------------------------------------------


def _page(page_id: str, kind: str, component: str, title: str, **extra) -> dict:
    page = {"page_id": page_id, "kind": kind, "component": component, "title": title}
    page.update(extra)
    return page


def plan_album_pages(
    modules: list[dict],
    texts_by_module: dict[str, dict[str, str]],
    project: dict,
    *,
    schedule_activities: list[dict] | None = None,
    site_zones: list[dict] | None = None,
    on_overflow: str = "error",
) -> dict:
    """选材＋绑定＋去重＋页型映射，产出图册计划（含诊断，不写文件）。

    页型映射（ADR-0046，用 ``visual.blocks`` 顺序与主题/角色选块，不硬编码八章）：
    封面（PT-01）、目录自动页码（PT-02）、章节页、主工法工序拆解＋节点/记录
    检查清单（PT-06）、分支补充工序＋复验清单、成品保护/雨季检查清单（PT-10）、
    质量通病表（PT-10）、进度与待核指标（PT-07/08）、进度横道整页大图（PT-07）、
    平面示意整页大图（PT-09）。条件冲突或超限（error 模式）抛 ``AlbumError``。
    """
    if on_overflow not in ("error", "split"):
        raise AlbumError("overflow_mode_invalid", f"on_overflow 须为 error/split: {on_overflow!r}", {})
    conditions = [str(c) for c in project.get("conditions") or []]
    values = dict(project.get("parameters") or {})
    selection = select_modules(modules, conditions)
    _check_condition_conflicts(modules, conditions, selection)
    selected_ids = list(selection.get("selected") or [])
    if not selected_ids:
        raise AlbumError(
            "no_module_selected",
            "项目条件未选中任何模块，拒绝生成空图册",
            {"conditions": conditions, "excluded": selection.get("excluded")},
        )
    by_id = {str(m.get("module_id")): m for m in modules}
    bound_all, pending = _bind_selected(modules, texts_by_module, selected_ids, values)
    owned, deduped = _dedupe_owned(modules, selected_ids, bound_all)

    # 进度与平面（同一合成数据；分支决定防水施工活动名）
    coating_selected = any("涂料" in " ".join(str(t) for t in by_id[mid].get("topics") or []) for mid in selected_ids)
    if schedule_activities is None:
        schedule_activities = synthetic_schedule_activities("涂料涂布施工" if coating_selected else "卷材铺贴施工")
    schedule = build_schedule_report(schedule_activities)
    site_svg = build_site_schematic_svg(site_zones)
    site_caption = (
        "图 9-1　施工平面示意（非施工图，尺寸及站位待核实）；数据来源：合成项目分区数据；"
        "单位：示意图（无比例，不作面积与净距结论）；日期口径：合成阶段示意（无测量日期）"
    )

    title = str(project.get("title") or "合成图册")
    subtitle = str(project.get("subtitle") or "")
    chapter_title = str(project.get("chapter_title") or "施工组织")
    date_label = str(project.get("date_label") or "2026年12月（合成）")
    pages: list[dict] = [
        _page("cover", "cover", "tb-cover", title, kicker="合成试点图册", subtitle=subtitle,
              meta=f"合成示例 · {date_label}"),
    ]
    pages.append(_page("toc", "toc", "tb-toc-page", "内容目录", kicker="目录"))
    section_sub = f"{chapter_title}：按项目条件分支选材，图册与文字型共用同一模块正文"
    pages.append(
        _page("section", "section", "tb-section-divider", chapter_title, kicker="章节", subtitle=section_sub)
    )

    missing: list[dict] = []
    schematic: list[dict] = [
        {
            "figure_id": "FIG-SITE",
            "view": "施工平面示意（合成绘制，非施工图）",
            "slot": "平面示意整页大图图位",
            "annotations": ["分区名称", "材料堆放与成品保护区相对关系", "运输通道走向"],
            "affected_pages": ["site-schematic"],
            "status": "schematic_pending_dimensions",
            "pending_items": list(SITE_PENDING_ITEMS),
            "note": "缺场地尺寸时只作示意，尺寸、坐标及站位待现场复核后另行精确复核",
        }
    ]

    for mid in selected_ids:
        module = by_id[mid]
        topics = [str(t) for t in module.get("topics") or []]
        bound_texts = bound_all.get(mid) or {}
        owned_blocks = _owned_blocks(module, bound_texts, owned)
        if not owned_blocks:
            continue
        slug = slugify(mid)
        texts_joined = "\n".join(t for _, t in owned_blocks)
        branch_of = module.get("branch_of")
        parent = by_id.get(str(branch_of)) if branch_of else None
        is_supplementary_branch = bool(branch_of) and str(branch_of) in selected_ids

        if is_supplementary_branch:
            label = _branch_label(module, parent)
            process_id = f"{slug}-process"
            checklist_id = f"{slug}-checklist"
            mutex = "、".join(str(m) for m in module.get("mutually_exclusive_with") or [])
            requires = "、".join(str(r) for r in module.get("requires") or [])
            banner = (
                f"条件分支：仅当项目条件满足「{requires}」时适用"
                + (f"，与「{mutex}」互斥，不得同页拼装" if mutex else "")
                + "；本页只呈现本分支做法。"
            )
            pages.append(
                _page(process_id, "process", "tb-process", f"{label}处理拆解", kicker="条件分支",
                      steps=[_step_label(t) for _, t in owned_blocks],
                      block_ids=[b for b, _ in owned_blocks], module_id=mid, note=banner)
            )
            pages.append(
                _page(checklist_id, "checklist", "tb-checklist", f"{label}复验清单", kicker="检查清单",
                      items=[t for _, t in owned_blocks],
                      block_ids=[b for b, _ in owned_blocks], module_id=mid, note=banner)
            )
            continue

        if "质量通病" in topics:
            rows = [_parse_defect_row(t) for _, t in owned_blocks]
            pages.append(
                _page(f"{slug}-table", "table", "tb-table-page", "质量通病防治表", kicker="参数与检查",
                      header=["通病", "发生部位", "常见原因", "预防", "发现方法"],
                      rows=rows, block_ids=[b for b, _ in owned_blocks], module_id=mid,
                      note="通病按发生部位、可能原因、预防与发现方法逐项登记；返修复验按同一发现方法复查。")
            )
            continue

        if "防水" in topics:
            coating = "涂膜" in texts_joined or "涂料" in topics
            method_label = "涂料涂膜" if coating else "卷材防水"
            process_blocks = [(b, t) for b, t in owned_blocks if _block_role(t, module) in ("process", "check")]
            record_blocks = [(b, t) for b, t in owned_blocks if _block_role(t, module) == "record"]
            process_id = f"{slug}-process"
            node_id = f"{slug}-node-checklist"
            if coating:
                view = "涂膜节点剖面图（胎体增强部位一布两涂构造）"
                annotations = ["涂膜道数与搭接宽度（待图纸核定）", "胎体铺设范围", "收口位置"]
            else:
                view = "屋面节点大样图（管道根部、变形缝、阴阳角平面与剖面）"
                annotations = ["搭接宽度（待图纸核定）", "封边范围", "附加层范围", "收口位置"]
            figure_id = f"FIG-NODE-{slug.upper()}"
            missing.append(
                {
                    "figure_id": figure_id,
                    "view": view,
                    "slot": "工序拆解页主图区与节点检查页图位（预留图号，当前无已核实工程图）",
                    "annotations": annotations,
                    "affected_pages": [process_id, node_id],
                    "module_id": mid,
                    "block_ids": [b for b, _ in process_blocks],
                    "status": "missing_verified_drawing",
                    "note": "不得以示意占位冒充已核实工程图；取得节点大样并核实标注后按预留图号补入",
                }
            )
            missing_note = (
                f"缺图诊断：{view}未取得已核实工程图，图位为主图区（预留 {figure_id}），"
                "本页以步骤与检查结论呈现，取得并核实标注后补入，不得以示意冒充。"
            )
            pages.append(
                _page(process_id, "process", "tb-process", f"{method_label}工序拆解", kicker="工序拆解",
                      steps=[_step_label(t) for _, t in process_blocks],
                      block_ids=[b for b, _ in process_blocks], module_id=mid, note=missing_note)
            )
            pages.append(
                _page(node_id, "checklist", "tb-checklist", "节点与过程检查清单", kicker="检查清单",
                      items=[t for _, t in process_blocks],
                      block_ids=[b for b, _ in process_blocks], module_id=mid, note=missing_note)
            )
            if record_blocks:
                pages.append(
                    _page(f"{slug}-record-checklist", "checklist", "tb-checklist", "交接与记录清单", kicker="检查清单",
                          items=[t for _, t in record_blocks],
                          block_ids=[b for b, _ in record_blocks], module_id=mid,
                          note="交接与归档要求按作业面逐项核对记录并签字确认；重复正文只完整呈现一次。")
                )
            continue

        # 成品保护 / 雨季 / 其余模块：整模块检查清单页
        checklist_title = "成品保护检查清单" if "成品保护" in topics else (
            "雨季响应检查清单" if ("雨季" in " ".join(topics) or "季节" in " ".join(topics)) else "施工检查清单"
        )
        checklist_id = f"{slug}-checklist"
        note = "逐项检查、发现损伤立即标识隔离，修复复查合格后方可开放通行或移交。"
        if "雨季" in " ".join(topics) or "季节" in " ".join(topics):
            note = "雨季响应按触发条件停复工，雨后复查合格并确认恢复条件后方可恢复施工；阈值无本次依据时保持待核。"
            missing.append(
                {
                    "figure_id": f"FIG-RAIN-{slug.upper()}",
                    "view": "雨季作业面排水路线与遮盖范围平面图",
                    "slot": "雨季响应检查页图位（预留图号，当前无已核实工程图）",
                    "annotations": ["排水去向", "遮盖范围", "材料垫高与堆放位置"],
                    "affected_pages": [checklist_id],
                    "module_id": mid,
                    "block_ids": [b for b, _ in owned_blocks],
                    "status": "missing_verified_drawing",
                    "note": "不得以示意占位冒充已核实工程图；取得排水路线图并核实后按预留图号补入",
                }
            )
        pages.append(
            _page(checklist_id, "checklist", "tb-checklist", checklist_title, kicker="检查清单",
                  items=[t for _, t in owned_blocks],
                  block_ids=[b for b, _ in owned_blocks], module_id=mid, note=note)
        )

    # 指标页（进度与待核，数值由 CPM/选材/绑定计算得出）
    report = schedule["report"]
    kpi_items = [
        (f"{report['project_duration_workdays']} 工作日", "总工期（CPM 计算）"),
        (f"{len(report['critical_activities'])} 项", "关键活动"),
        (f"{len(selected_ids)} 个", "选用模块"),
        (f"{len(pending)} 项", "待核参数（见报告）"),
    ]
    pages.append(
        _page("kpi", "kpi", "tb-kpi", "进度与待核指标", kicker="关键指标", items=kpi_items,
              note=f"数据来源：{report['source']}；单位：工作日；{report['date_basis']}。待核参数取得依据后回填，不沿用历史旧值。")
    )
    pages.append(
        _page("schedule-gantt", "bigimage", "tb-bigimage", "进度横道图（合成项目）", kicker="整页大图",
              asset="assets/schedule-gantt.svg", caption=schedule["caption"], figure_id="FIG-SCHED")
    )
    pages.append(
        _page("site-schematic", "bigimage", "tb-bigimage", "施工平面示意（非施工图）", kicker="整页大图",
              asset="assets/site-schematic.svg", caption=site_caption, figure_id="FIG-SITE")
    )

    # 显式拆页（仅可分页项）与超限诊断
    splits: list[dict] = []
    if on_overflow == "split":
        pages, splits = _split_overflow_pages(pages)
    diagnostics = _diagnose_pages(pages, schedule_svg=schedule["svg"], site_svg=site_svg)
    if diagnostics:
        first = diagnostics[0]
        raise AlbumError(
            "page_over_limit",
            f"图册页面超限（{first.get('code')}，页 {first.get('page_id')}，组件 {first.get('component')}）：{first.get('reason')}",
            {"diagnostics": diagnostics, **first},
        )

    # 文件名、预期页码与目录锚点（目录排除目录页本身，含封面）
    for index, page in enumerate(pages, 1):
        page["file"] = f"{index:02d}-{slugify(page['page_id'])}.typ"
        page["expected_pdf_page"] = index
    toc_page = next(p for p in pages if p["kind"] == "toc")
    toc_page["toc_entries"] = [
        (str(p["title"]), str(p["page_id"])) for p in pages if p["kind"] != "toc"
    ]

    block_pages: dict[str, int] = {}
    for page in pages:
        if page["kind"] not in ("checklist", "table"):
            continue
        mid = page.get("module_id")
        for bid in page.get("block_ids") or []:
            block_pages.setdefault(f"{mid}/{bid}", int(page["expected_pdf_page"]))

    shared_figures = [
        {
            "figure_id": "FIG-SCHED",
            "kind": "schedule_gantt",
            "asset": "assets/schedule-gantt.svg",
            "caption": schedule["caption"],
            "source": report["source"],
            "unit": "工作日",
            "date_basis": report["date_basis"],
        },
        {
            "figure_id": "FIG-SITE",
            "kind": "site_schematic",
            "asset": "assets/site-schematic.svg",
            "caption": site_caption,
            "source": "合成项目分区数据（distill.album 合成分区表）",
            "unit": "示意图（无比例，尺寸待核）",
            "date_basis": "合成阶段示意（无测量日期）",
        },
    ]
    return {
        "pages": pages,
        "selection": selection,
        "selected": selected_ids,
        "bound": bound_all,
        "pending": pending,
        "deduped": deduped,
        "missing_figures": missing,
        "schematic_figures": schematic,
        "schedule": schedule,
        "site_svg": site_svg,
        "site_caption": site_caption,
        "shared_figures": shared_figures,
        "block_pages": block_pages,
        "splits": splits,
        "project": project,
    }


def _split_overflow_pages(pages: list[dict]) -> tuple[list[dict], list[dict]]:
    """显式拆页：工序/清单/表行超限时按上限分块并加「（续）」标题。"""
    out: list[dict] = []
    splits: list[dict] = []
    for page in pages:
        kind = page["kind"]
        chunks: list[list] | None = None
        key = ""
        limit = 0
        if kind == "process" and len(page.get("steps") or []) > PROCESS_MAX_STEPS:
            key, limit = "steps", PROCESS_MAX_STEPS
            chunks = [page["steps"][i:i + limit] for i in range(0, len(page["steps"]), limit)]
            block_chunks = [page["block_ids"][i:i + limit] for i in range(0, len(page["block_ids"]), limit)] if page.get("block_ids") else None
        elif kind == "checklist" and len(page.get("items") or []) > CHECKLIST_MAX_ITEMS:
            key, limit = "items", CHECKLIST_MAX_ITEMS
            chunks = [page["items"][i:i + limit] for i in range(0, len(page["items"]), limit)]
            block_chunks = [page["block_ids"][i:i + limit] for i in range(0, len(page["block_ids"]), limit)] if page.get("block_ids") else None
        elif kind == "table" and len(page.get("rows") or []) > TABLE_MAX_ROWS:
            key, limit = "rows", TABLE_MAX_ROWS
            chunks = [page["rows"][i:i + limit] for i in range(0, len(page["rows"]), limit)]
            block_chunks = [page["block_ids"][i:i + limit] for i in range(0, len(page["block_ids"]), limit)] if page.get("block_ids") else None
        else:
            out.append(page)
            continue
        assert chunks is not None and block_chunks is not None
        for idx, chunk in enumerate(chunks):
            copied = dict(page)
            copied[key] = chunk
            copied["block_ids"] = list(block_chunks[idx])
            if idx > 0:
                copied["page_id"] = f"{page['page_id']}-part{idx + 1}"
                copied["title"] = f"{page['title']}（续）"
                note = str(copied.get("note") or "")
                copied["note"] = (note + " " if note else "") + "本页为显式拆分续页，与前页同属一页型，不得合并缩字。"
            out.append(copied)
        splits.append(
            {"page_id": page["page_id"], "component": page["component"], "field": key, "limit": limit, "parts": len(chunks)}
        )
    return out, splits


def _diagnose_pages(pages: list[dict], *, schedule_svg: str, site_svg: str) -> list[dict]:
    """写入前超限诊断：定位页码语义页 id、组件与原因（不静默处理）。"""
    diagnostics: list[dict] = []

    def _add(page: dict, code: str, reason: str, **extra) -> None:
        diagnostics.append(
            {"code": code, "page_id": page.get("page_id"), "component": page.get("component"), "reason": reason, **extra}
        )

    for page in pages:
        title = str(page.get("title") or "")
        if len(title) > TITLE_MAX_CHARS:
            _add(page, "title_too_long", f"标题 {len(title)} 字超过上限 {TITLE_MAX_CHARS} 字: {title[:30]}")
        kind = page["kind"]
        if kind == "process":
            steps = page.get("steps") or []
            if len(steps) > PROCESS_MAX_STEPS:
                _add(page, "process_too_many_steps", f"工序步骤 {len(steps)} 项超过上限 {PROCESS_MAX_STEPS} 项")
            for step in steps:
                if len(str(step)) > BLOCK_MAX_CHARS:
                    _add(page, "block_text_too_long", f"步骤标签过长（{len(str(step))} 字超过 {BLOCK_MAX_CHARS} 字）")
        elif kind == "checklist":
            items = [str(i) for i in page.get("items") or []]
            if len(items) > CHECKLIST_MAX_ITEMS:
                _add(page, "checklist_too_many_items", f"清单 {len(items)} 项超过上限 {CHECKLIST_MAX_ITEMS} 项，须显式拆页")
            total = sum(len(i) for i in items)
            if total > CHECKLIST_MAX_CHARS:
                _add(page, "checklist_text_too_long", f"清单总字数 {total} 超过上限 {CHECKLIST_MAX_CHARS} 字，须显式拆页")
            for bid, item in zip(page.get("block_ids") or [], items):
                if len(item) > BLOCK_MAX_CHARS:
                    _add(page, "block_text_too_long", f"块 {bid} 正文 {len(item)} 字超过上限 {BLOCK_MAX_CHARS} 字，拆页不可分单块，须改写或换版")
        elif kind == "table":
            rows = page.get("rows") or []
            if len(rows) > TABLE_MAX_ROWS:
                _add(page, "table_too_many_rows", f"表格 {len(rows)} 行超过上限 {TABLE_MAX_ROWS} 行，须显式拆页或改宽表版式")
            for r_idx, row in enumerate(rows):
                for cell in row:
                    if len(str(cell)) > TABLE_CELL_MAX_CHARS:
                        _add(page, "table_cell_too_long", f"第 {r_idx + 1} 行单元格 {len(str(cell))} 字超过上限 {TABLE_CELL_MAX_CHARS} 字")
        elif kind == "bigimage":
            svg = schedule_svg if page.get("figure_id") == "FIG-SCHED" else site_svg
            diag = diagnose_figure_aspect(svg, page_id=str(page.get("page_id")), component=str(page.get("component")))
            if diag:
                diagnostics.append(diag)
    return diagnostics


# ---------------------------------------------------------------------------
# 工程写入
# ---------------------------------------------------------------------------


def render_album_readme(plan: dict, project: dict) -> str:
    """图册工程 README（确定性文本，注明生成/验收命令与已知缺口）。"""
    lines = [
        f"# 图册型工程（{project.get('title', '合成图册')}，S24 合成）",
        "",
        "由 `distill.album` 从 S23 模块工作区（`../expected/`，7 模块）与"
        "同一项目条件生成：选材、参数绑定与去重与文字型（`../document/`）"
        "共用同一模块正文；本目录整份复制到仓库外，只需 Typst 与系统字体编译。",
        "",
        "## 生成与验收命令",
        "",
        "在仓库根执行：",
        "",
        "```text",
        "uv run --all-extras python examples/distill-roof/build_album.py",
        "typst compile main.typ   # 在本目录（仓外复制件）执行",
        "```",
        "",
        "Python API（无新增 CLI）：`load_module_workspace` + "
        "`synthetic_project(\"a\")` + `write_album_project`；页数/尺寸/"
        "关键文本与目录页码核对见 `tests/test_s24_album.py`。",
        "",
        "## 页型映射（预期 PDF 页码，编译后以目录自动页码复核）",
        "",
        "| 预期页 | 标题 | 组件 | 模块 | 块 |",
        "|---|---|---|---|---|",
    ]
    for page in plan["pages"]:
        blocks = "、".join(str(b) for b in page.get("block_ids") or []) or "—"
        lines.append(
            f"| {page.get('expected_pdf_page')} | {page.get('title')} | {page.get('component')} "
            f"| {page.get('module_id') or '—'} | {blocks} |"
        )
    lines += ["", "## 缺图诊断", ""]
    if plan["missing_figures"]:
        for item in plan["missing_figures"]:
            lines.append(
                f"- `{item['figure_id']}` 视图：{item['view']}；图位：{item['slot']}；"
                f"标注：{'、'.join(item['annotations'])}；影响页：{'、'.join(item['affected_pages'])}；"
                f"状态：{item['status']}。{item['note']}。"
            )
    else:
        lines.append("- 无缺图诊断项。")
    for item in plan.get("schematic_figures") or []:
        lines.append(
            f"- `{item['figure_id']}` {item['view']}；待核：{'、'.join(item['pending_items'])}。{item['note']}。"
        )
    lines += ["", "## 待核参数", ""]
    if plan["pending"]:
        for item in plan["pending"]:
            lines.append(
                f"- {item.get('label')}（`{item.get('key')}`）：模块 {item.get('module_id')}，"
                f"影响块 {'、'.join(str(b) for b in item.get('blocks') or [])}，所需依据类型 {item.get('needed_from')}。"
            )
    else:
        lines.append("- 无待核参数。")
    lines += [
        "",
        "## 已知缺口",
        "",
        "- 节点大样等已核实工程图未取得（见缺图诊断），不得以示意冒充已核实工程图。",
        "- 平面示意无比例、尺寸及站位待核实，不作面积与净距结论。",
        "- 字体为回退列表（Source Han Sans、Noto Sans SC、SimHei、DejaVu Sans），正式工程以指定字体逐页复核回退。",
        "- 机器编译与结构检查通过不等于人工逐页视觉签认，签认状态待补。",
        "",
    ]
    return "\n".join(lines)


def write_album_project(
    modules: list[dict],
    texts_by_module: dict[str, dict[str, str]],
    project: dict,
    out_dir: Path | str,
    *,
    on_overflow: str = "error",
    schedule_activities: list[dict] | None = None,
    site_zones: list[dict] | None = None,
) -> dict:
    """规划并写出完整 16:9 Typst 工程（先内存渲染校验，通过后落盘）。

    冲突/超限（error 模式）在写任何文件前抛 ``AlbumError``，不留半套工程。
    返回 ``album-report.json`` 同构报告（页序、选材、待核、缺图、拆页、共用图表）。
    """
    plan = plan_album_pages(
        modules,
        texts_by_module,
        project,
        schedule_activities=schedule_activities,
        site_zones=site_zones,
        on_overflow=on_overflow,
    )
    templates_dir = resource_root("templates") / "visual"
    template_files = {
        "base.typ": templates_dir / "base.typ",
        "layouts.typ": templates_dir / "layouts.typ",
        "theme.typ": templates_dir / "themes" / "engineering.typ",
    }
    for name, path in template_files.items():
        if not path.is_file():
            raise AlbumError("template_missing", f"缺少图册模板文件: {name}", {"file": name})
    text_files: dict[str, str] = {
        "main.typ": render_main_typ(plan["pages"]),
        "README.md": render_album_readme(plan, project),
        "assets/schedule-gantt.svg": plan["schedule"]["svg"],
        "assets/site-schematic.svg": plan["site_svg"],
    }
    for page in plan["pages"]:
        text_files[f"pages/{page['file']}"] = render_page_typ(page)
    report = {
        "synthetic": True,
        "tender_id": project.get("tender_id"),
        "title": project.get("title"),
        "conditions": list(project.get("conditions") or []),
        "selected": plan["selected"],
        "excluded": plan["selection"].get("excluded"),
        "pending": plan["pending"],
        "deduped": plan["deduped"],
        "missing_figures": plan["missing_figures"],
        "schematic_figures": plan["schematic_figures"],
        "splits": plan["splits"],
        "shared_figures": plan["shared_figures"],
        "schedule": {
            "project_duration_workdays": plan["schedule"]["report"]["project_duration_workdays"],
            "critical_activities": plan["schedule"]["report"]["critical_activities"],
            "activities": plan["schedule"]["report"]["activities"],
            "source": plan["schedule"]["report"]["source"],
            "unit": plan["schedule"]["report"]["unit"],
            "date_basis": plan["schedule"]["report"]["date_basis"],
        },
        "block_pages": plan["block_pages"],
        "pages": [
            {
                "page_id": p["page_id"],
                "title": p["title"],
                "kind": p["kind"],
                "component": p["component"],
                "module_id": p.get("module_id"),
                "block_ids": list(p.get("block_ids") or []),
                "file": p["file"],
                "expected_pdf_page": p["expected_pdf_page"],
            }
            for p in plan["pages"]
        ],
    }
    text_files["album-report.json"] = json.dumps(report, ensure_ascii=False, indent=2) + "\n"

    root = Path(out_dir).expanduser().resolve()
    (root / "pages").mkdir(parents=True, exist_ok=True)
    (root / "assets").mkdir(parents=True, exist_ok=True)
    for relative, content in text_files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    for name, source in template_files.items():
        (root / name).write_bytes(source.read_bytes())
    return report


def write_album_from_workspace(
    workspace_dir: Path | str,
    project: dict,
    out_dir: Path | str,
    *,
    on_overflow: str = "error",
) -> dict:
    """从模块工作区目录写出图册工程（示例脚本与测试的入口）。"""
    loaded = load_module_workspace(workspace_dir)
    return write_album_project(
        loaded["modules"], loaded["texts_by_module"], project, out_dir, on_overflow=on_overflow
    )


__all__ = [
    "AlbumError",
    "BLOCK_MAX_CHARS",
    "CHECKLIST_MAX_CHARS",
    "CHECKLIST_MAX_ITEMS",
    "FIGURE_ASPECT_MAX",
    "FIGURE_ASPECT_MIN",
    "PROCESS_MAX_STEPS",
    "SITE_PENDING_ITEMS",
    "SYNTHETIC_SITE_ZONES",
    "SYNTHETIC_TENDER_A",
    "SYNTHETIC_TENDER_B",
    "TABLE_CELL_MAX_CHARS",
    "TABLE_MAX_ROWS",
    "TITLE_MAX_CHARS",
    "build_schedule_report",
    "build_site_schematic_svg",
    "diagnose_figure_aspect",
    "load_module_workspace",
    "plan_album_pages",
    "render_album_readme",
    "synthetic_project",
    "synthetic_schedule_activities",
    "write_album_from_workspace",
    "write_album_project",
]
