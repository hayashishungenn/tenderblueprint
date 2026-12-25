"""42 模块覆盖报告（S26）：首批清单逐单元报 available / pending / no_sample。

清单固定为蒸馏任务书第 4.4 节的 42 个首批模块单元（5 类：施工组织 8、
分部分项 10、专业工程 8、安全质量环境 8、季节及应急 8），不增删、不以
分支模块重复计数。当前工作区只有屋面防水、成品保护、质量通病、雨季施工
四类有可复用（``reusable`` 且正文非空）模块，其余单元如实标
``no_sample`` 并列缺口原因与所需资料；没有样本时绝不生成空模块或占位
正文凑数。模块状态非 ``reusable`` 或正文为空的匹配单元标 ``pending``。

可用率分开报告（口径写明，避免混算）：
- 模块单元口径：available 单元数 / 42；
- 类别口径：至少一个可用单元的类别数 / 5（``category_any_rate``），以及
  全部单元可用的类别数 / 5（``category_full_rate``）；
- 每类再单列该类 available / planned。

本模块纯 Python API，不注册 CLI，不改 ``modules.py``/``package.py`` 既有
语义；从工作区或内容包读取模块时只复用其加载函数。真实资料根不在本模块
读取范围内，报告不写绝对路径（只记来源目录名/包版本）。
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9_.\-]+)?$")

# 任务书第 4.4 节首批清单（固定顺序）：(类别, 单元名, 主题匹配组)。
# 每组为一组「或」别名，组间为「与」：模块 topics 须每组至少命中一个别名
# （别名与 topic 互为子串视为命中，如「屋面」与「屋面防水」）。
UNIT_DEFS: tuple[tuple[str, str, tuple[tuple[str, ...], ...]], ...] = (
    # 施工组织（8）
    ("施工组织", "施工准备", (("施工准备",),)),
    ("施工组织", "总体部署", (("总体部署",),)),
    ("施工组织", "区段流水", (("区段流水", "流水施工"),)),
    ("施工组织", "进度保障", (("进度保障", "进度计划"),)),
    ("施工组织", "资源计划", (("资源计划",),)),
    ("施工组织", "阶段平面", (("阶段平面", "施工平面", "平面布置"),)),
    ("施工组织", "专业交接", (("专业交接",),)),
    ("施工组织", "移交保修", (("移交保修", "移交", "保修"),)),
    # 分部分项（10）
    ("分部分项", "土方", (("土方",),)),
    ("分部分项", "钢筋", (("钢筋",),)),
    ("分部分项", "模板", (("模板",),)),
    ("分部分项", "混凝土", (("混凝土",),)),
    ("分部分项", "砌体", (("砌体",),)),
    ("分部分项", "屋面防水", (("屋面",), ("防水",))),
    ("分部分项", "隔墙", (("隔墙",),)),
    ("分部分项", "吊顶", (("吊顶",),)),
    ("分部分项", "地坪", (("地坪", "地面"),)),
    ("分部分项", "成品保护", (("成品保护",),)),
    # 专业工程（8）
    ("专业工程", "暖通", (("暖通",),)),
    ("专业工程", "给排水", (("给排水",),)),
    ("专业工程", "电气", (("电气",),)),
    ("专业工程", "弱电", (("弱电",),)),
    ("专业工程", "消防", (("消防",),)),
    ("专业工程", "钢结构", (("钢结构",),)),
    ("专业工程", "幕墙", (("幕墙",),)),
    ("专业工程", "装修改造", (("装修改造", "装修"),)),
    # 安全质量环境（8）
    ("安全质量环境", "安全文明", (("安全文明", "文明施工"),)),
    ("安全质量环境", "作业风险", (("作业风险", "风险"),)),
    ("安全质量环境", "质量计划", (("质量计划",),)),
    ("安全质量环境", "样板管理", (("样板",),)),
    ("安全质量环境", "质量通病", (("质量通病",),)),
    ("安全质量环境", "环境保护", (("环境保护", "环境"),)),
    ("安全质量环境", "扬尘治理", (("扬尘",),)),
    ("安全质量环境", "绿色施工", (("绿色施工", "绿色"),)),
    # 季节及应急（8）
    ("季节及应急", "防疫", (("防疫", "疫情"),)),
    ("季节及应急", "防暑降温", (("防暑", "降温"),)),
    ("季节及应急", "防寒防冻", (("防寒", "防冻"),)),
    ("季节及应急", "冬期施工", (("冬期", "冬季"),)),
    ("季节及应急", "防台风", (("防台风", "台风"),)),
    ("季节及应急", "防汛", (("防汛", "防洪"),)),
    ("季节及应急", "雨季施工", (("雨季",),)),
    ("季节及应急", "应急组织", (("应急",),)),
)

CATEGORY_ORDER: tuple[str, ...] = ("施工组织", "分部分项", "专业工程", "安全质量环境", "季节及应急")

# 任务书第 4.4 节各类的配套成果（缺口所需资料的第二项）。
CATEGORY_SUPPORTING: dict[str, list[str]] = {
    "施工组织": ["流水表", "计划图", "资源曲线和总平面图位"],
    "分部分项": ["工艺流程", "节点索引与检查表"],
    "专业工程": ["系统界面", "预留预埋、试验和交接表"],
    "安全质量环境": ["分区责任、检查、整改复查和记录样式"],
    "季节及应急": ["触发条件、值守职责、资源及恢复记录"],
}

_COVERAGE_STATUSES = ("available", "pending", "no_sample")


def _topic_hit(alias: str, topics: list[str]) -> bool:
    return any(alias == t or alias in t or t in alias for t in topics if t)


def module_matches_unit(module: dict, groups: tuple[tuple[str, ...], ...]) -> bool:
    """模块 topics 是否满足该单元的全部主题组（组内任一别名命中即可）。"""
    topics = [str(t) for t in module.get("topics") or []]
    if not topics:
        return False
    return all(any(_topic_hit(alias, topics) for alias in group) for group in groups)


def _block_count(module: dict, texts_by_module: dict | None) -> int:
    if texts_by_module is not None and module.get("module_id") in texts_by_module:
        return len(texts_by_module[module.get("module_id")] or {})
    return len(module.get("blocks") or [])


def _needed_materials(category: str, unit_name: str) -> list[str]:
    items = [
        f"「{unit_name}」完整施工/管理正文（对象与触发、准备条件、做法或岗位动作、检查、异常处置、记录与交接/恢复）",
        f"本类配套成果：{'、'.join(CATEGORY_SUPPORTING.get(category, []))}",
        "适用条件登记（requires/excludes）、参数及依据来源类型（缺失参数不得沿用旧值）",
    ]
    return items


def build_catalog_coverage(
    modules: list[dict],
    texts_by_module: dict[str, dict[str, str]] | None = None,
    *,
    source_info: dict | None = None,
) -> dict:
    """按固定 42 单元清单统计覆盖（纯函数，不读文件、不写文件）。

    ``modules`` 为模块 ``meta`` dict 列表（可带 catalog 条目形态，须含
    ``module_id/status/topics`` 与块数或正文）；给出 ``texts_by_module``
    时以正文块数判空模块。可用（available）须同时满足：状态
    ``reusable``、正文非空、主题匹配。分支模块与主模块同属一个单元时
    只计该单元一次，分支 id 列为支撑模块。
    """
    module_rows: list[dict] = []
    for module in modules:
        mid = str(module.get("module_id") or "")
        if not mid:
            continue
        count = _block_count(module, texts_by_module)
        usable = module.get("status") == "reusable" and count > 0
        module_rows.append(
            {
                "module_id": mid,
                "status": module.get("status"),
                "version": module.get("version"),
                "topics": [str(t) for t in module.get("topics") or []],
                "block_count": count,
                "usable": usable,
                "matched_units": [],
            }
        )
    by_id = {row["module_id"]: row for row in module_rows}
    raw_by_id = {str(m.get("module_id")): m for m in modules if m.get("module_id")}

    units: list[dict] = []
    for category, unit_name, groups in UNIT_DEFS:
        matching: list[dict] = []
        for row in module_rows:
            if module_matches_unit(raw_by_id[row["module_id"]], groups):
                matching.append(row)
                row["matched_units"].append(unit_name)
        usable_modules = [r["module_id"] for r in matching if r["usable"]]
        if usable_modules:
            status = "available"
            reason = (
                "有可复用且正文非空的匹配模块（" + "、".join(usable_modules) + "），可作草稿素材"
            )
            gap_reason = ""
        elif matching:
            status = "pending"
            details = "；".join(
                f"{r['module_id']}（状态 {r['status']}，块数 {r['block_count']}）" for r in matching
            )
            reason = f"有匹配模块但未达可用（须 reusable 且正文非空）：{details}"
            gap_reason = "匹配模块尚未复核为 reusable 或正文为空，不计可用"
        else:
            status = "no_sample"
            reason = "当前模块库无主题匹配的样本模块"
            gap_reason = "无样本：未蒸馏该单元模块，不得以空标题或占位正文计数"
        units.append(
            {
                "category": category,
                "unit": unit_name,
                "unit_id": f"{category}/{unit_name}",
                "status": status,
                "available": status == "available",
                "module_ids": usable_modules,  # 计入该单元的可用模块
                "supporting_module_ids": sorted(r["module_id"] for r in matching),
                "matching_modules": [
                    {
                        "module_id": r["module_id"],
                        "status": r["status"],
                        "block_count": r["block_count"],
                        "usable": r["usable"],
                    }
                    for r in matching
                ],
                "reason": reason,
                "gap_reason": gap_reason,
                "needed_materials": [] if status == "available" else _needed_materials(category, unit_name),
                "next_step": (
                    ""
                    if status == "available"
                    else "补齐所需资料→结构提取→蒸馏归并→复核为 reusable 后重新统计；本轮不生成空模块"
                ),
            }
        )

    categories: list[dict] = []
    for category in CATEGORY_ORDER:
        cat_units = [u for u in units if u["category"] == category]
        available_count = sum(1 for u in cat_units if u["status"] == "available")
        pending_count = sum(1 for u in cat_units if u["status"] == "pending")
        categories.append(
            {
                "category": category,
                "planned": len(cat_units),
                "available": available_count,
                "pending": pending_count,
                "no_sample": len(cat_units) - available_count - pending_count,
                "availability_rate": round(available_count / len(cat_units), 4) if cat_units else 0.0,
                "supporting_results": list(CATEGORY_SUPPORTING.get(category, [])),
                "units": cat_units,
            }
        )

    available_units = [u for u in units if u["status"] == "available"]
    summary = {
        "planned_units": len(units),  # 42
        "available_units": len(available_units),
        "pending_units": sum(1 for u in units if u["status"] == "pending"),
        "no_sample_units": sum(1 for u in units if u["status"] == "no_sample"),
        "gap_units": sum(1 for u in units if u["status"] != "available"),
        # 模块单元口径。
        "unit_availability_rate": round(len(available_units) / len(units), 4) if units else 0.0,
        # 类别口径（与单元口径分开，禁止混算）。
        "category_count": len(categories),
        "categories_with_any_available": sum(1 for c in categories if c["available"] > 0),
        "category_any_rate": round(
            sum(1 for c in categories if c["available"] > 0) / len(categories), 4
        )
        if categories
        else 0.0,
        "categories_fully_available": sum(
            1 for c in categories if c["planned"] and c["available"] == c["planned"]
        ),
        "category_full_rate": round(
            sum(1 for c in categories if c["planned"] and c["available"] == c["planned"])
            / len(categories),
            4,
        )
        if categories
        else 0.0,
        "usable_module_count": sum(1 for r in module_rows if r["usable"]),
        "mapped_module_count": sum(1 for r in module_rows if r["matched_units"]),
        "supporting_module_ids": sorted(
            {mid for u in available_units for mid in u["supporting_module_ids"]}
        ),
    }
    report: dict = {
        "format": "tenderblueprint-catalog-coverage",
        "format_version": "1.0",
        "planned_total": len(UNIT_DEFS),
        "statuses": list(_COVERAGE_STATUSES),
        "summary": summary,
        "categories": categories,
        "units": units,
        "modules": sorted(module_rows, key=lambda r: r["module_id"]),
        "note": (
            "42 单元为任务书第 4.4 节首批清单；可用须 reusable 且正文非空。"
            "分支模块只计为支撑模块、不重复计单元；无样本单元标 no_sample，"
            "不生成空模块或占位正文。"
        ),
    }
    if source_info:
        report["source"] = copy.deepcopy(source_info)
    return report


def coverage_from_workspace(path: Path | str) -> dict:
    """从模块工作区或内容包生成覆盖报告（不写报告文件，只返回 dict）。

    工作区须含 ``modules/<id>/{meta,body}``；内容包可为库根、发布目录或
    ``current.json``（只取目录中 ``available_module_ids`` 的模块，已撤销
    模块不计可用）。报告的 ``source`` 只记目录名/包版本，不记绝对路径。
    """
    from .workspace import WorkspaceError, load_module_workspace

    raw = Path(path).expanduser()
    resolved = raw if raw.is_absolute() else (Path.cwd() / raw)
    source_info: dict = {"name": resolved.name}
    modules: list[dict] = []
    texts: dict[str, dict[str, str]] = {}

    is_package = (
        (resolved / "manifest.json").is_file()
        or resolved.name == "current.json"
        or (resolved / "releases").is_dir()
        or (resolved / "current.json").is_file()
    )
    if is_package:
        from .package import PackageError, rebuild_catalog

        if (resolved / "manifest.json").is_file():
            release_dir = resolved
        elif resolved.name == "current.json":
            doc = json.loads(resolved.read_text(encoding="utf-8"))
            version = str(doc.get("package_version") or doc.get("version") or "")
            # R2.2.10：current.json 版本先 fullmatch，再拼接 releases/ 路径。
            if not _VERSION_RE.fullmatch(version):
                raise ValueError(f"current.json 版本不合法，拒绝拼接路径: {version!r}")
            release_dir = resolved.parent / "releases" / version
        else:
            doc = json.loads((resolved / "current.json").read_text(encoding="utf-8"))
            version = str(doc.get("package_version") or doc.get("version") or "")
            if not _VERSION_RE.fullmatch(version):
                raise ValueError(f"current.json 版本不合法，拒绝拼接路径: {version!r}")
            release_dir = resolved / "releases" / version
        try:
            rebuilt = rebuild_catalog(release_dir)
        except PackageError as exc:
            raise ValueError(f"内容包不可读，无法统计覆盖: {exc.code}") from exc
        available = set(rebuilt.get("available_module_ids") or [])
        try:
            loaded = load_module_workspace(release_dir)
        except WorkspaceError as exc:
            raise ValueError(f"内容包模块不可读，无法统计覆盖: {exc.code}") from exc
        modules = [m for m in loaded["modules"] if str(m.get("module_id")) in available]
        texts = {mid: loaded["texts_by_module"][mid] for mid in available if mid in loaded["texts_by_module"]}
        source_info.update(
            {
                "kind": "package",
                "name": release_dir.name,
                "package_version": rebuilt.get("package_version"),
                "package_kind": rebuilt.get("package_kind"),
                "available_module_ids": sorted(available),
                "revoked_module_ids": list(rebuilt.get("revoked_module_ids") or []),
            }
        )
    else:
        try:
            loaded = load_module_workspace(resolved)
        except WorkspaceError as exc:
            raise ValueError(f"模块工作区不可读，无法统计覆盖: {exc.code}") from exc
        modules = list(loaded["modules"])
        texts = dict(loaded["texts_by_module"])
        source_info.update({"kind": "workspace"})
    return build_catalog_coverage(modules, texts, source_info=source_info)


def render_coverage_markdown(report: dict) -> str:
    """覆盖报告 → Markdown 表（类别汇总 + 逐单元状态，确定性文本）。"""
    summary = report.get("summary") or {}
    lines = [
        "# 42 模块覆盖报告（S26，合成工作区口径）",
        "",
        f"- 计划单元：{summary.get('planned_units')}；可用：{summary.get('available_units')}；"
        f"待核：{summary.get('pending_units')}；无样本：{summary.get('no_sample_units')}",
        f"- 模块单元口径可用率：{summary.get('unit_availability_rate')}（available/{summary.get('planned_units')}）",
        f"- 类别口径（任一可用）：{summary.get('categories_with_any_available')}/{summary.get('category_count')}"
        f"，可用率 {summary.get('category_any_rate')}；全部可用类别："
        f"{summary.get('categories_fully_available')}，可用率 {summary.get('category_full_rate')}",
        "",
        "| 类别 | 计划 | 可用 | 待核 | 无样本 | 类别可用率 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for cat in report.get("categories") or []:
        lines.append(
            f"| {cat.get('category')} | {cat.get('planned')} | {cat.get('available')} "
            f"| {cat.get('pending')} | {cat.get('no_sample')} | {cat.get('availability_rate')} |"
        )
    lines += [
        "",
        "## 逐单元状态",
        "",
        "| 类别 | 单元 | 状态 | 可用模块 | 支撑模块 | 原因/缺口 |",
        "|---|---|---|---|---|---|",
    ]
    for unit in report.get("units") or []:
        mods = "、".join(unit.get("module_ids") or []) or "—"
        supporting = "、".join(unit.get("supporting_module_ids") or []) or "—"
        detail = unit.get("reason") or unit.get("gap_reason") or ""
        lines.append(
            f"| {unit.get('category')} | {unit.get('unit')} | {unit.get('status')} "
            f"| {mods} | {supporting} | {detail} |"
        )
    lines += ["", "无样本单元不生成空模块或占位正文；分支模块只计为支撑模块。", ""]
    return "\n".join(lines)


__all__ = [
    "CATEGORY_ORDER",
    "CATEGORY_SUPPORTING",
    "UNIT_DEFS",
    "build_catalog_coverage",
    "coverage_from_workspace",
    "module_matches_unit",
    "render_coverage_markdown",
]
