"""正衡/表格/进度/平面同源数据链路（S18）。

以 S05 编译器（``compile_work_package_plan``）为唯一计算源：工程量取自
本项目清单（BoQ），Python 负责单位换算、持续时间、依赖关系、资源峰值
与几何检查；分区/工作包/活动/资源/图表/评分项 ID 统一登记在案例
``data/ids.json``，正衡引用、图表、进度图与平面图引用同一 ID。

设备进场延期演练：基线 payload 经 ``apply_equipment_delay`` 施加变体
（到货门里程碑 → 卸货的 FS 时距增加、材料到货日期按日历推进）后重新
编译，卸货/搬运/就位/调试自动重排；基线与变体逐活动比对生成差异报告，
存在总时差时总工期可不变，但须由计算结果指出被消耗总时差的活动。

失败语义：纯函数 ``build_data_link`` 对编译失败（blocked/infeasible/
unknown）、ID 未闭合、失效引用、未映射评分项、未声明假设、旧日期残留
或精确几何失败返回非 ``ok`` 状态并保留问题清单（图件为 ``None``，不以
基线数值静默替换）；``write_data_link_outputs`` 写失败报告后抛
``DataLinkError`` 并清除旧的成功产物，不写半套结果。

几何边界：缺场地尺寸时只输出示意图与待核项（``status="schematic"``），
不生成坐标、面积或净距；仅当调用方显式提供已标定尺寸时才经
``engineering.geometry.check_layout`` 做精确复核。
"""

from __future__ import annotations

import copy
import json
from datetime import date, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from ..graphics.schedule import gantt_svg, network_svg
from .work_calendar import CalendarError, WorkCalendar
from .work_packages import compile_work_package_plan

__all__ = [
    "DataLinkError",
    "apply_equipment_delay",
    "validate_id_map",
    "yard_occupancies",
    "build_diff_report",
    "render_site_plan",
    "find_stale_dates",
    "build_data_link",
    "write_data_link_outputs",
]

_ONE_DAY = timedelta(days=1)


class DataLinkError(RuntimeError):
    """数据链路构建/校验失败（带稳定 code 与完整诊断）。"""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _text(value: object) -> str:
    return str(value).strip() if isinstance(value, str) else ""


def _issue(code: str, message: str, **extra: object) -> dict:
    return {"code": code, "severity": "error", "message": message, **extra}


def _rows_by_id(compiled: dict) -> dict[str, dict]:
    doc = compiled.get("flow") or {}
    schedule = doc.get("schedule") or {}
    return {str(r.get("id")): r for r in schedule.get("activities") or []}


def _total_float(row: dict) -> float:
    if row.get("total_float_days") is not None:
        return float(row["total_float_days"])  # type: ignore[arg-type]
    return float(row.get("total_float") or 0)


# ---------------------------------------------------------------------------
# 延期变体：到货门 FS 时距 + 材料到货日期按日历推进
# ---------------------------------------------------------------------------


def apply_equipment_delay(payload: dict, spec: dict) -> dict:
    """返回施加设备延期后的 payload 深拷贝（不修改输入）。

    变体规格（见案例 ``variant.json``）：``gate_work_package_id``（到货门
    里程碑）、``gated_work_package_id``（被门控的卸货工作包）、
    ``material_work_package_id``/``material_name``（待推迟到货的材料）、
    ``delay_workdays``（正整数工作日）。到货日期按被门控工作包的日历以
    工作日推进（跳过周末/停工日），规格无效时抛 ``DataLinkError``。
    """
    if not isinstance(payload, dict) or not isinstance(spec, dict):
        raise DataLinkError("invalid_delay_spec", "payload/spec 必须是对象")
    delay = spec.get("delay_workdays")
    if isinstance(delay, bool) or not isinstance(delay, int) or delay <= 0:
        raise DataLinkError(
            "invalid_delay_spec", f"delay_workdays 须为正整数: {delay!r}"
        )
    gate_id = _text(spec.get("gate_work_package_id"))
    gated_id = _text(spec.get("gated_work_package_id"))
    mat_wp_id = _text(spec.get("material_work_package_id")) or gated_id
    mat_name = _text(spec.get("material_name"))
    if not gate_id or not gated_id or not mat_name:
        raise DataLinkError(
            "invalid_delay_spec",
            "须指定 gate_work_package_id/gated_work_package_id/material_name",
        )
    out = copy.deepcopy(payload)
    wps = {str(w.get("work_package_id")): w for w in out.get("work_packages") or []}
    gated = wps.get(gated_id)
    if gated is None:
        raise DataLinkError("invalid_delay_spec", f"被门控工作包不存在: {gated_id}")
    # 门边时距：FS lag 增加 delay 个工作日
    edge_found = False
    for pred in gated.get("predecessors") or []:
        pred_id = _text(
            pred.get("work_package_id") or pred.get("from_work_package_id") or pred.get("id")
        )
        if pred_id == gate_id:
            lag = pred.get("lag_days", 0)
            if isinstance(lag, bool) or not isinstance(lag, int):
                raise DataLinkError(
                    "invalid_delay_spec", f"前置边 lag_days 非整数: {lag!r}"
                )
            pred["lag_days"] = lag + delay
            edge_found = True
    if not edge_found:
        raise DataLinkError(
            "invalid_delay_spec", f"未找到到货门边 {gate_id} -> {gated_id}"
        )
    # 材料到货日期按日历推进 delay 个工作日
    mat_wp = wps.get(mat_wp_id)
    if mat_wp is None:
        raise DataLinkError(
            "invalid_delay_spec", f"材料所属工作包不存在: {mat_wp_id}"
        )
    entry = next(
        (m for m in mat_wp.get("materials") or [] if _text(m.get("name")) == mat_name),
        None,
    )
    if entry is None:
        raise DataLinkError(
            "invalid_delay_spec", f"工作包 {mat_wp_id} 无材料: {mat_name}"
        )
    arrival_raw = _text(entry.get("arrival_date"))
    if not arrival_raw:
        raise DataLinkError(
            "invalid_delay_spec", f"材料 {mat_name} 未登记基线到货日期，无法推进"
        )
    calendar_id = _text(mat_wp.get("calendar_id")) or _text(out.get("default_calendar_id"))
    cal_raw = next(
        (
            c
            for c in out.get("calendars") or []
            if isinstance(c, dict) and _text(c.get("calendar_id")) == calendar_id
        ),
        None,
    )
    if cal_raw is None:
        raise DataLinkError(
            "invalid_delay_spec", f"材料日历未登记: {calendar_id or '(空)'}"
        )
    try:
        cal = WorkCalendar.from_dict(cal_raw)
        base = date.fromisoformat(arrival_raw)
        entry["arrival_date"] = cal.date_at(base, delay).isoformat()
    except (CalendarError, ValueError) as exc:
        raise DataLinkError(
            "invalid_delay_spec", f"到货日期推进失败: {exc}"
        ) from exc
    return out


# ---------------------------------------------------------------------------
# ID 映射闭合校验
# ---------------------------------------------------------------------------


def validate_id_map(ids_doc: dict, payload: dict, compiled: dict | None) -> list[dict]:
    """校验 ids.json 映射与 payload/编译结果是否闭合。

    返回问题清单（空 = 闭合）。``compiled`` 为 ``compile_work_package_plan``
    结果（失败时只做 payload 级校验，不跳过活动级检查的其余部分）。
    """
    issues: list[dict] = []
    if not isinstance(ids_doc, dict) or not isinstance(payload, dict):
        return [_issue("invalid_reference", "ids/payload 必须是对象")]
    if _text(ids_doc.get("case_id")) != _text(payload.get("case_id")):
        issues.append(
            _issue(
                "invalid_reference",
                f"ids.case_id 与 payload.case_id 不一致: "
                f"{ids_doc.get('case_id')!r} != {payload.get('case_id')!r}",
            )
        )

    def _dup(items: list, key: str, label: str) -> set[str]:
        seen: set[str] = set()
        for item in items or []:
            value = _text(item.get(key)) if isinstance(item, dict) else ""
            if not value:
                issues.append(
                    _issue("invalid_reference", f"{label} 项缺少 {key}: {item!r}")
                )
                continue
            if value in seen:
                issues.append(
                    _issue("duplicate_id", f"{label} ID 重复: {value}", **{key: value})
                )
            seen.add(value)
        return seen

    seg_entries = [s for s in ids_doc.get("segments") or [] if isinstance(s, dict)]
    wp_entries = [w for w in ids_doc.get("work_packages") or [] if isinstance(w, dict)]
    res_entries = [r for r in ids_doc.get("resources") or [] if isinstance(r, dict)]
    fig_entries = [f for f in ids_doc.get("figures") or [] if isinstance(f, dict)]
    sco_entries = [s for s in ids_doc.get("scoring_items") or [] if isinstance(s, dict)]
    id_segments = _dup(seg_entries, "segment_id", "分区")
    id_wps = _dup(wp_entries, "work_package_id", "工作包")
    id_activities = _dup(wp_entries, "activity_id", "活动")
    id_resources = _dup(res_entries, "resource_id", "资源")
    id_figures = _dup(fig_entries, "figure_id", "图表")
    id_scoring = _dup(sco_entries, "scoring_id", "评分项")
    # 工作包/活动允许同名别名（一一对应），但图表/评分/资源不得与活动撞名
    for value in sorted(id_figures & id_activities):
        issues.append(_issue("duplicate_id", f"图表 ID 与活动 ID 相同: {value}"))
    for value in sorted(id_scoring & id_activities):
        issues.append(_issue("duplicate_id", f"评分项 ID 与活动 ID 相同: {value}"))
    for value in sorted(id_figures & id_scoring):
        issues.append(_issue("duplicate_id", f"图表 ID 与评分项 ID 相同: {value}"))

    payload_wps = {
        _text(w.get("work_package_id")): w
        for w in payload.get("work_packages") or []
        if isinstance(w, dict) and _text(w.get("work_package_id"))
    }
    payload_segments = {
        _text(s.get("segment_id"))
        for s in payload.get("segments") or []
        if isinstance(s, dict) and _text(s.get("segment_id"))
    }
    for sid in sorted(payload_segments - id_segments):
        issues.append(
            _issue("missing_id_mapping", f"分区未登记映射: {sid}", segment_id=sid)
        )
    for sid in sorted(id_segments - payload_segments):
        issues.append(
            _issue("invalid_reference", f"映射引用不存在的分区: {sid}", segment_id=sid)
        )
    for wp_id in sorted(set(payload_wps) - id_wps):
        issues.append(
            _issue(
                "missing_id_mapping",
                f"工作包未登记映射: {wp_id}",
                work_package_id=wp_id,
            )
        )
    for wp_id in sorted(id_wps - set(payload_wps)):
        issues.append(
            _issue(
                "invalid_reference",
                f"映射引用不存在的工作包: {wp_id}",
                work_package_id=wp_id,
            )
        )

    compiled_activities: set[str] | None = None
    if compiled and compiled.get("work_packages"):
        compiled_activities = {
            _text(a.get("id"))
            for a in compiled["work_packages"].get("activities") or []
        }
    for entry in wp_entries:
        wp_id = _text(entry.get("work_package_id"))
        raw = payload_wps.get(wp_id)
        if raw is None:
            continue
        if _text(entry.get("segment_id")) != _text(raw.get("segment_id")):
            issues.append(
                _issue(
                    "invalid_reference",
                    f"工作包 {wp_id} 映射 segment_id 与输入不一致",
                    work_package_id=wp_id,
                )
            )
        if _text(entry.get("process_id")) != _text(raw.get("process_id")):
            issues.append(
                _issue(
                    "invalid_reference",
                    f"工作包 {wp_id} 映射 process_id 与输入不一致",
                    work_package_id=wp_id,
                )
            )
        if _text(entry.get("boq_item_id")) != _text(raw.get("boq_item_id")):
            issues.append(
                _issue(
                    "invalid_reference",
                    f"工作包 {wp_id} 映射 boq_item_id 与输入不一致",
                    work_package_id=wp_id,
                )
            )
        act_id = _text(entry.get("activity_id"))
        if compiled_activities is not None and act_id not in compiled_activities:
            issues.append(
                _issue(
                    "invalid_reference",
                    f"工作包 {wp_id} 映射活动 {act_id} 不在编译活动清单中",
                    work_package_id=wp_id,
                    activity_id=act_id,
                )
            )

    # ---- 资源映射 ----
    payload_crews = {
        _text((w.get("crew") or {}).get("crew_id"))
        for w in payload_wps.values()
        if isinstance(w.get("crew"), dict) and _text((w.get("crew") or {}).get("crew_id"))
    }
    mapped_crews = {
        _text(r.get("crew_id"))
        for r in res_entries
        if _text(r.get("kind")) == "labor" and _text(r.get("crew_id"))
    }
    for crew_id in sorted(payload_crews - mapped_crews):
        issues.append(
            _issue("missing_id_mapping", f"班组资源未登记映射: {crew_id}", crew_id=crew_id)
        )
    payload_machines = {
        _text(m.get("name"))
        for w in payload_wps.values()
        for m in w.get("machinery") or []
        if isinstance(m, dict) and _text(m.get("name"))
    }
    mapped_machines = {
        _text(r.get("name"))
        for r in res_entries
        if _text(r.get("kind")) == "equipment" and _text(r.get("name"))
    }
    for name in sorted(payload_machines - mapped_machines):
        issues.append(
            _issue(
                "missing_id_mapping",
                f"机械设备未登记映射: {name}",
                machinery=name,
            )
        )

    # ---- 图表 / 评分映射 ----
    payload_activity_ids = set(payload_wps)
    if compiled_activities:
        payload_activity_ids = compiled_activities
    for fig in fig_entries:
        fid = _text(fig.get("figure_id"))
        for field in ("source", "unit", "body_ref"):
            if not _text(fig.get(field)):
                issues.append(
                    _issue(
                        "invalid_reference",
                        f"图表 {fid} 缺少 {field}（须写明数据来源/单位/正文引用位置）",
                        figure_id=fid,
                    )
                )
        for act_id in fig.get("activity_ids") or []:
            if _text(act_id) not in payload_activity_ids:
                issues.append(
                    _issue(
                        "invalid_reference",
                        f"图表 {fid} 引用不存在的活动: {act_id}",
                        figure_id=fid,
                        activity_id=_text(act_id),
                    )
                )
    referenced_figures: set[str] = set()
    for item in sco_entries:
        sid = _text(item.get("scoring_id"))
        fig_ids = [_text(f) for f in item.get("figure_ids") or [] if _text(f)]
        if not fig_ids or not _text(item.get("body_ref")):
            issues.append(
                _issue(
                    "unmapped_scoring_item",
                    f"评分项 {sid} 未映射图表或正文位置",
                    scoring_id=sid,
                )
            )
        for fid in fig_ids:
            referenced_figures.add(fid)
            if fid not in id_figures:
                issues.append(
                    _issue(
                        "invalid_reference",
                        f"评分项 {sid} 引用不存在的图表: {fid}",
                        scoring_id=sid,
                        figure_id=fid,
                    )
                )
    for fid in sorted(id_figures - referenced_figures):
        issues.append(
            _issue(
                "unmapped_scoring_item",
                f"图表 {fid} 未被任何评分项映射",
                figure_id=fid,
            )
        )

    # ---- 假设登记 ----
    ids_assumptions = {
        _text(a.get("assumption_id"))
        for a in ids_doc.get("assumptions") or []
        if isinstance(a, dict) and _text(a.get("assumption_id"))
    }
    payload_assumptions = {
        _text(a.get("assumption_id"))
        for a in payload.get("assumptions") or []
        if isinstance(a, dict) and _text(a.get("assumption_id"))
    }
    for aid in sorted(ids_assumptions ^ payload_assumptions):
        issues.append(
            _issue(
                "undeclared_assumption",
                f"假设 {aid} 在 ids 与 payload 登记不一致（须双边登记）",
                assumption_id=aid,
            )
        )
    for wp_id, raw in sorted(payload_wps.items()):
        prod = raw.get("productivity")
        if not isinstance(prod, dict):
            continue
        if _text(prod.get("source_type")) == "assumption":
            aid = _text(prod.get("assumption_id") or prod.get("assumption_ref"))
            if not aid or aid not in ids_assumptions or aid not in payload_assumptions:
                issues.append(
                    _issue(
                        "undeclared_assumption",
                        f"工作包 {wp_id} 假设生产率引用未登记假设: {aid or '(空)'}",
                        work_package_id=wp_id,
                        assumption_id=aid,
                    )
                )

    # ---- 工程量单位登记 ----
    symbols = {
        _text(u.get("symbol"))
        for u in payload.get("units") or []
        if isinstance(u, dict) and _text(u.get("symbol"))
    }
    if symbols:
        for item in payload.get("boq_items") or []:
            if not isinstance(item, dict):
                continue
            unit = _text(item.get("unit"))
            if unit and unit not in symbols:
                issues.append(
                    _issue(
                        "unknown_unit",
                        f"清单项 {_text(item.get('item_id'))} 单位未登记: {unit}",
                        boq_item_id=_text(item.get("item_id")),
                        unit=unit,
                    )
                )
        for wp_id, raw in sorted(payload_wps.items()):
            unit = _text(raw.get("unit"))
            if unit and unit not in symbols:
                issues.append(
                    _issue(
                        "unknown_unit",
                        f"工作包 {wp_id} 工程量单位未登记: {unit}",
                        work_package_id=wp_id,
                        unit=unit,
                    )
                )
            prod = raw.get("productivity")
            if isinstance(prod, dict) and _text(prod.get("unit")):
                qty_unit = _text(prod["unit"]).split("/")[0].strip()  # type: ignore[union-attr]
                if qty_unit and qty_unit not in symbols:
                    issues.append(
                        _issue(
                            "unknown_unit",
                            f"工作包 {wp_id} 生产率量单位未登记: {qty_unit}",
                            work_package_id=wp_id,
                            unit=qty_unit,
                        )
                    )
    issues.sort(key=lambda i: (i["code"], str(i.get("work_package_id") or i.get("figure_id") or "")))
    return issues


# ---------------------------------------------------------------------------
# 临时堆场占用期（到货 → 搬运完成）
# ---------------------------------------------------------------------------


def yard_occupancies(
    compiled: dict,
    payload: dict | None = None,
    ids_doc: dict | None = None,
) -> list[dict]:
    """逐分区堆场占用：到货日期（卸货材料）至搬运完成日。

    ``compiled`` 须为 ok 的编译结果；缺卸货/搬运/材料到货时抛
    ``DataLinkError``（不静默跳过分区）。工作日数经日历计数（无 payload
    时以逐日汇总的日期序列计数，日期均在项目期内时精确）。
    """
    if not compiled or compiled.get("status") != "ok" or not compiled.get("work_packages"):
        raise DataLinkError("yard_data_missing", "编译未成功，无法计算堆场占用期")
    wp_doc = {
        w["work_package_id"]: w
        for w in compiled["work_packages"]["work_packages"]
    }
    yard_by_segment: dict[str, str] = {}
    if ids_doc:
        for seg in ids_doc.get("segments") or []:
            if isinstance(seg, dict) and _text(seg.get("yard_id")):
                yard_by_segment[_text(seg.get("segment_id"))] = _text(seg["yard_id"])
    materials = compiled["labor"]["materials"]
    daily_dates = [
        r["date"] for r in compiled["labor"]["daily_totals"] if r.get("date")
    ]
    calendars: dict[str, WorkCalendar] = {}
    if payload:
        for raw in payload.get("calendars") or []:
            if isinstance(raw, dict) and _text(raw.get("calendar_id")):
                try:
                    calendars[_text(raw["calendar_id"])] = WorkCalendar.from_dict(raw)
                except CalendarError:
                    pass
    out: list[dict] = []
    segments = sorted(
        {w["segment_id"] for w in wp_doc.values() if w.get("segment_id")}
    )
    for seg in segments:
        unload = next(
            (
                w
                for w in wp_doc.values()
                if w.get("segment_id") == seg and w.get("process_id") == "unload"
            ),
            None,
        )
        move = next(
            (
                w
                for w in wp_doc.values()
                if w.get("segment_id") == seg and w.get("process_id") == "move"
            ),
            None,
        )
        if unload is None or move is None:
            raise DataLinkError(
                "yard_data_missing", f"分区 {seg} 缺卸货/搬运工作包，无法计算堆场占用"
            )
        mat = next(
            (
                m
                for m in materials
                if m.get("needed_work_package_id") == unload["work_package_id"]
                and m.get("arrival_date")
            ),
            None,
        )
        if mat is None:
            raise DataLinkError(
                "yard_data_missing",
                f"分区 {seg} 卸货材料未登记到货日期，堆场占用期未知",
            )
        arrival = str(mat["arrival_date"])
        end = str((move.get("schedule") or {}).get("finish_date") or "")
        if not end:
            raise DataLinkError("yard_data_missing", f"分区 {seg} 搬运完成日缺失")
        cal = calendars.get(_text(move.get("calendar_id")))
        if cal is not None:
            start_d, end_d = date.fromisoformat(arrival), date.fromisoformat(end)
            workdays = 0
            cur = start_d
            while cur <= end_d:
                if cal.is_workday(cur):
                    workdays += 1
                cur += _ONE_DAY
        else:
            workdays = sum(1 for d in daily_dates if arrival <= d <= end)
        out.append(
            {
                "segment_id": seg,
                "yard_id": yard_by_segment.get(seg, f"YARD-{seg}"),
                "arrival_date": arrival,
                "start_date": (unload.get("schedule") or {}).get("start_date"),
                "end_date": end,
                "workdays": workdays,
                "unload_work_package_id": unload["work_package_id"],
                "move_work_package_id": move["work_package_id"],
            }
        )
    return out


# ---------------------------------------------------------------------------
# 基线 vs 变体差异报告（含总时差吸收解释）
# ---------------------------------------------------------------------------


def build_diff_report(baseline: dict, variant: dict, spec: dict) -> dict:
    """逐活动比对两次编译：时移、总时差消耗、总工期与峰值变化。"""
    delay = spec.get("delay_workdays") if isinstance(spec, dict) else None
    if baseline.get("status") != "ok" or variant.get("status") != "ok":
        failed = baseline if baseline.get("status") != "ok" else variant
        return {
            "status": failed.get("status", "blocked"),
            "delay_workdays": delay,
            "explanation": "编译失败，无法生成差异报告（失败状态保留，见 report.issues）。",
        }
    b_rows, v_rows = _rows_by_id(baseline), _rows_by_id(variant)
    shifts = {
        act: int(v_rows[act]["es"]) - int(b_rows[act]["es"])
        for act in sorted(set(b_rows) & set(v_rows))
        if int(v_rows[act]["es"]) - int(b_rows[act]["es"]) != 0
    }
    unchanged = sorted(
        act
        for act in set(b_rows) & set(v_rows)
        if act not in shifts
    )
    absorbed = [
        act
        for act in sorted(set(b_rows) & set(v_rows), key=lambda a: (b_rows[a]["es"], a))
        if _total_float(b_rows[act]) > 0 and _total_float(v_rows[act]) < _total_float(b_rows[act])
    ]
    # 决定不变关键活动开工的未顺延前置（吸收落点）
    driving: list[str] = []
    for act in unchanged:
        if not v_rows[act].get("critical"):
            continue
        wp_doc = next(
            (
                w
                for w in variant["work_packages"]["work_packages"]
                if w["work_package_id"] == act
            ),
            None,
        )
        if wp_doc is None:
            continue
        for pred in wp_doc.get("predecessors") or []:
            pid = _text(pred.get("id"))
            if pid in unchanged and int(v_rows[pid]["es"]) == int(b_rows[pid]["es"]):
                driving.append(pid)
    driving = sorted(set(driving))
    b_dur = int(baseline["flow"]["schedule"]["project_duration_workdays"])
    v_dur = int(variant["flow"]["schedule"]["project_duration_workdays"])
    delta = v_dur - b_dur
    gated = _text(spec.get("gated_work_package_id")) if isinstance(spec, dict) else ""
    if delta == 0:
        explanation = (
            f"设备到货推迟 {delay} 个工作日（被门控活动 {gated}）由总时差吸收："
            f"受影响活动 {sorted(shifts)} 的基线总时差被消耗（{absorbed}）；"
            f"决定后续关键活动开工的未顺延前置为 {driving}，"
            f"总工期保持 {v_dur} 个工作日，完成日不变"
            f"（{variant['work_packages']['contract']['project_finish_date']}）。"
        )
    else:
        explanation = (
            f"设备到货推迟 {delay} 个工作日（被门控活动 {gated}）：总时差不足以全额吸收，"
            f"总工期由 {b_dur} 变为 {v_dur} 个工作日（{delta:+d}）；"
            f"被消耗总时差的活动为 {absorbed}，未顺延前置为 {driving}。"
        )
    return {
        "status": "ok",
        "delay_workdays": delay,
        "gated_work_package_id": gated,
        "total_duration_baseline_workdays": b_dur,
        "total_duration_variant_workdays": v_dur,
        "total_duration_delta_workdays": delta,
        "finish_date_baseline": baseline["work_packages"]["contract"].get(
            "project_finish_date"
        ),
        "finish_date_variant": variant["work_packages"]["contract"].get(
            "project_finish_date"
        ),
        "start_shifts": shifts,
        "unchanged_activities": unchanged,
        "absorbed_by": absorbed,
        "driving_predecessors": driving,
        "labor_peak_baseline": (baseline["labor"]["totals"] or {}).get("labor_peak"),
        "labor_peak_variant": (variant["labor"]["totals"] or {}).get("labor_peak"),
        "explanation": explanation,
    }


# ---------------------------------------------------------------------------
# 阶段平面图：缺尺寸只给示意；给尺寸才做精确几何复核
# ---------------------------------------------------------------------------


def _schematic_svg(site_doc: dict) -> str:
    zones = [z for z in site_doc.get("zones") or [] if isinstance(z, dict)]
    boxes: list[str] = []
    x = 60
    for idx, zone in enumerate(zones):
        seg = _text(zone.get("segment_id")) or f"ZONE-{idx}"
        yard = _text(zone.get("yard_id")) or "YARD"
        label = _text(zone.get("label")) or yard
        boxes.append(
            f'<rect x="{x}" y="150" width="220" height="120" fill="#E8E0C8" stroke="#8A6D1F"/>'
            f'<text x="{x + 110}" y="195" text-anchor="middle" font-size="15" fill="#12304A">{escape(seg)} · {escape(yard)}</text>'
            f'<text x="{x + 110}" y="220" text-anchor="middle" font-size="12" fill="#6B7785">临时堆场（示意）</text>'
            f'<text x="{x + 110}" y="245" text-anchor="middle" font-size="12" fill="#6B7785">{escape(label[:40])}</text>'
        )
        x += 270
    width = max(700, x + 40)
    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="420" viewBox="0 0 {width} 420">',
            '<rect width="100%" height="100%" fill="#ffffff"/>',
            '<text x="40" y="48" font-size="22" font-weight="bold" fill="#12304A">阶段平面图（示意图）尺寸待核</text>',
            '<text x="40" y="80" font-size="14" fill="#6B7785">不按比例，不含坐标与尺寸；位置、面积与净距待现场复核后另行精确复核</text>',
            *boxes,
            '<text x="40" y="330" font-size="14" fill="#6B7785">运输路线：场外道路 → 临时堆场 → 机房就位点（走向示意，宽度与转弯半径待核）</text>',
            '<text x="40" y="365" font-size="14" fill="#6B7785">数据来源：data/site.json + 变体编译堆场占用期；正文引用见 FIG-06</text>',
            "</svg>",
        ]
    )


def render_site_plan(site_doc: dict, compiled: dict) -> dict:
    """阶段平面：缺尺寸 → schematic（零精确量）；有已标定尺寸 → 精确复核。"""
    if not isinstance(site_doc, dict):
        raise DataLinkError("invalid_site", "site_doc 必须是对象")
    provided = _text(site_doc.get("dimension_status")) == "provided"
    calibrated = bool(site_doc.get("calibrated"))
    boundary = site_doc.get("boundary")
    if not provided or not calibrated or not boundary:
        pending = [
            str(p)
            for p in site_doc.get("pending_items") or []
            if _text(str(p))
        ]
        if not pending:
            pending = ["场地边界坐标与坐标系", "临时堆场尺寸", "运输路线宽度"]
        return {
            "status": "schematic",
            "svg": _schematic_svg(site_doc),
            "pending_items": pending,
            "boundary_area_m2": None,
            "checks_executed": [],
            "checks_skipped": ["precise_geometry_skipped_dimensions_missing"],
            "issues": [],
            "unit": "米（待核）",
            "calibrated": False,
        }
    # 精确路径：尺寸已提供但不完整时 fail-closed，不降级冒充示意通过
    from ..engineering.geometry import (
        FeatureSpec,
        GeometryError,
        RouteSpec,
        SiteSpec,
        check_layout,
    )

    def _ring(coords: object) -> tuple[tuple[float, float], ...]:
        if not isinstance(coords, list) or len(coords) < 3:
            raise DataLinkError("invalid_site", "多边形坐标不足（须至少 3 个点）")
        pts: list[tuple[float, float]] = []
        for point in coords:  # type: ignore[union-attr]
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                raise DataLinkError("invalid_site", f"坐标无效: {point!r}")
            pts.append((float(point[0]), float(point[1])))
        return tuple(pts)

    features: list[FeatureSpec] = []
    for feat in site_doc.get("features") or []:
        if not isinstance(feat, dict):
            raise DataLinkError("invalid_site", "features 项必须是对象")
        features.append(
            FeatureSpec(
                id=_text(feat.get("feature_id")),
                kind=_text(feat.get("kind")) or "facility",
                exterior=_ring(feat.get("coordinates")),
                label=_text(feat.get("label")),
            )
        )
    routes: list[RouteSpec] = []
    for route in site_doc.get("routes") or []:
        if not isinstance(route, dict):
            raise DataLinkError("invalid_site", "routes 项必须是对象")
        width = route.get("width_m")
        if isinstance(width, bool) or not isinstance(width, (int, float)) or float(width) <= 0:
            raise DataLinkError(
                "invalid_site",
                f"路线 {_text(route.get('feature_id'))} 缺少有效 width_m",
            )
        coords = route.get("coordinates")
        if not isinstance(coords, list) or len(coords) < 2:
            raise DataLinkError("invalid_site", "路线坐标不足（须至少 2 个点）")
        points = tuple((float(p[0]), float(p[1])) for p in coords)  # type: ignore[index]
        routes.append(
            RouteSpec(
                id=_text(route.get("feature_id")),
                points=points,
                width_m=float(width),
                label=_text(route.get("label")),
            )
        )
    try:
        result = check_layout(
            SiteSpec(
                boundary=_ring(boundary),
                features=tuple(features),
                routes=tuple(routes),
                calibrated=True,
                coordinate_system=_text(site_doc.get("coordinate_system")) or "local-m",
            )
        )
    except GeometryError as exc:
        raise DataLinkError(
            "precise_geometry_invalid", f"精确几何无法构建: {exc}", {"code": getattr(exc, "code", "")}
        ) from exc
    data = result.as_dict()
    status = "precise_check_failed" if result.has_errors else "precise_checked"
    polys: list[str] = []
    for feat in features:
        pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in feat.exterior)
        polys.append(f'<polygon points="{pts}" fill="#E8E0C8" stroke="#8A6D1F"/>')
    svg = "\n".join(
        [
            '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="420" viewBox="0 0 800 420">',
            '<rect width="100%" height="100%" fill="#ffffff"/>',
            '<text x="40" y="40" font-size="20" font-weight="bold" fill="#12304A">阶段平面图（已标定复核）</text>',
            *polys,
            f'<text x="40" y="390" font-size="13" fill="#6B7785">边界面积 {data["boundary_area_m2"]} m^2；数据源 data/site.json（已标定）</text>',
            "</svg>",
        ]
    )
    return {
        "status": status,
        "svg": svg,
        "pending_items": [],
        "boundary_area_m2": data["boundary_area_m2"],
        "checks_executed": data["checks_executed"],
        "checks_skipped": data["checks_skipped"],
        "issues": data["issues"],
        "unit": "米",
        "calibrated": True,
    }


# ---------------------------------------------------------------------------
# 旧日期残留检查
# ---------------------------------------------------------------------------


def find_stale_dates(baseline: dict, variant: dict, texts: dict[str, str]) -> list[dict]:
    """变体产物中不得残留已变更活动的基线日期（同行上下文判定）。

    仅当同一行同时出现活动 ID 与其基线日期、且不含对应变体日期时判为
    残留，避免项目开工日等合法共用日期误报。
    """
    if baseline.get("status") != "ok" or variant.get("status") != "ok":
        return []
    b_rows, v_rows = _rows_by_id(baseline), _rows_by_id(variant)
    changed: dict[str, dict[str, str]] = {}
    for act in set(b_rows) & set(v_rows):
        stale = {
            str(b_rows[act].get("start_date")): str(v_rows[act].get("start_date")),
            str(b_rows[act].get("finish_date")): str(v_rows[act].get("finish_date")),
        }
        expect = {
            str(v_rows[act].get("start_date")),
            str(v_rows[act].get("finish_date")),
        }
        bad = {s: e for s, e in stale.items() if s != e and s != "None"}
        if bad and bad.keys() - expect:
            changed[act] = {s: e for s, e in bad.items() if s not in expect}
    issues: list[dict] = []
    for name, text in sorted(texts.items()):
        for line in str(text).splitlines():
            for act, mapping in changed.items():
                if act not in line:
                    continue
                for stale_date, expect_date in mapping.items():
                    if stale_date in line and expect_date not in line:
                        issues.append(
                            _issue(
                                "stale_date_residual",
                                f"{name} 中活动 {act} 残留旧日期 {stale_date}（应为 {expect_date}）",
                                artifact=name,
                                activity_id=act,
                                stale_date=stale_date,
                                expected_date=expect_date,
                            )
                        )
    return issues


# ---------------------------------------------------------------------------
# 构建：基线 + 变体 + 七图 + 正文摘录（纯函数）
# ---------------------------------------------------------------------------


def _figure_meta(ids_doc: dict, variant: dict) -> list[dict]:
    contract = variant["work_packages"]["contract"]
    time_range = {
        "start": contract.get("project_start_date"),
        "end": contract.get("project_finish_date"),
    }
    out: list[dict] = []
    for fig in ids_doc.get("figures") or []:
        if not isinstance(fig, dict):
            continue
        out.append(
            {
                "figure_id": _text(fig.get("figure_id")),
                "title": _text(fig.get("title")),
                "kind": _text(fig.get("kind")),
                "source": _text(fig.get("source")),
                "unit": _text(fig.get("unit")),
                "body_ref": _text(fig.get("body_ref")),
                "time_range": time_range,
                "activity_ids": list(fig.get("activity_ids") or []),
            }
        )
    return out


def _build_artifacts(
    ids_doc: dict,
    baseline: dict,
    variant: dict,
    diff: dict,
    yards: list[dict],
    site: dict,
) -> dict[str, str]:
    metas = {f["figure_id"]: f for f in _figure_meta(ids_doc, variant)}
    flow = variant["flow"]
    labor = variant["labor"]
    rows = _rows_by_id(variant)
    machinery = []
    for entry in labor["machinery"]:
        wp_id = entry["work_package_id"]
        machinery.append(
            {
                **entry,
                "start_date": (rows.get(wp_id) or {}).get("start_date"),
                "finish_date": (rows.get(wp_id) or {}).get("finish_date"),
            }
        )
    schedule = flow["draw_data"]["schedule"]
    docs: dict[str, object] = {
        "variant/FIG-01-zone-flow.json": {
            **metas["FIG-01"],
            "flow_type": flow.get("flow_type"),
            "steps": flow.get("steps"),
            "segments": flow.get("segments"),
            "special_activities": flow.get("special_activities"),
        },
        "variant/FIG-02-handover.json": {
            **metas["FIG-02"],
            "edges": variant["handover"]["edges"],
            "segment_transfers": variant["handover"]["segment_transfers"],
        },
        "variant/FIG-03-labor-curve.json": {
            **metas["FIG-03"],
            "daily_totals": labor["daily_totals"],
            "peaks": labor.get("peaks"),
            "totals": labor["totals"],
            "by_trade": labor.get("by_trade"),
        },
        "variant/FIG-04-equipment-usage.json": {
            **metas["FIG-04"],
            "machinery": machinery,
            "materials": labor["materials"],
        },
        "variant/FIG-07-diff-report.json": {**metas["FIG-07"], **diff},
    }
    artifacts: dict[str, str] = {
        rel: json.dumps(doc, ensure_ascii=False, indent=2) for rel, doc in docs.items()
    }
    artifacts["variant/FIG-05-gantt.svg"] = gantt_svg(schedule)
    artifacts["variant/FIG-05-network.svg"] = network_svg(schedule)
    artifacts["variant/FIG-06-site-plan.svg"] = str(site["svg"])
    contract = variant["work_packages"]["contract"]
    totals = labor["totals"]
    lines = [
        "# 设备进场延期变体正文摘录（合成草稿，与 FIG 同源）",
        "",
        f"数据来源：variant compile（baseline 与 variant 同一编译器）；项目期 "
        f"{contract.get('project_start_date')} 至 {contract.get('project_finish_date')}"
        f"（{contract.get('project_duration_workdays')} 个工作日，FIG-05）。",
        "",
        "## FIG-01 分区流水",
        f"流水类型 {flow.get('flow_type')}；步距见 FIG-01-zone-flow.json（{metas['FIG-01']['body_ref']}）。",
        "",
        "## FIG-02 工序交接",
        f"交接边日期由网络计算，见 FIG-02-handover.json（{metas['FIG-02']['body_ref']}）。",
        "",
        "## FIG-03/FIG-04 资源",
        f"劳动力峰值 {totals.get('labor_peak')} 人/日（{totals.get('labor_peak_date')}，FIG-03）；"
        f"设备台班见 FIG-04（{metas['FIG-04']['body_ref']}）。",
        "",
        "## FIG-05 进度图",
        f"关键路径见横道图/网络图（{metas['FIG-05']['body_ref']}）。",
        "",
        "## FIG-06 阶段平面",
        (
            "缺场地尺寸：只给示意图与待核项（见 FIG-06-site-plan.svg）。"
            if site["status"] == "schematic"
            else "已标定尺寸并完成几何复核（见 FIG-06-site-plan.svg）。"
        ),
        "",
        "## FIG-07 差异报告",
        f"{diff.get('explanation', '')}",
        "",
        "## 逐活动计划日期（变体）",
    ]
    for act in sorted(rows, key=lambda a: (str(rows[a].get("start_date")), a)):
        row = rows[act]
        lines.append(
            f"- {act}（{row.get('name')}）：{row.get('start_date')} 开工，"
            f"{row.get('finish_date')} 完成（{row.get('duration')} 个工作日）。"
        )
    lines += [
        "",
        "## 临时堆场占用期（变体）",
    ]
    for yard in yards:
        lines.append(
            f"- {yard['yard_id']}（{yard['segment_id']}）：{yard['arrival_date']} 到货，"
            f"{yard['end_date']} 搬运完成，共 {yard['workdays']} 个工作日。"
        )
    lines += [
        "",
        "评分响应：SC-01～SC-04 分值、图件与正文位置见 ids.json scoring_items；"
        "假设与待核事项见 report.json。",
    ]
    artifacts["variant/body.md"] = "\n".join(lines) + "\n"
    return artifacts


def build_data_link(
    payload: dict,
    ids_doc: dict,
    site_doc: dict,
    spec: dict,
) -> dict:
    """纯构建：基线/变体编译 + ID 闭合 + 七图 + 正文 + 残留检查。

    任一环节失败保留失败状态（``figures``/``artifacts`` 为 ``None``/空），
    不以基线或示意数值替换变体结果。
    """
    try:
        variant_payload = apply_equipment_delay(payload, spec)
    except DataLinkError as exc:
        return {
            "status": "blocked",
            "issues": [_issue(exc.code, str(exc))],
            "baseline": None,
            "variant": None,
            "diff": None,
            "figures": None,
            "site": None,
            "yards": None,
            "artifacts": {},
        }
    baseline = compile_work_package_plan(payload)
    variant = compile_work_package_plan(variant_payload)
    issues: list[dict] = []
    issues.extend(validate_id_map(ids_doc, payload, baseline))
    for result in (baseline, variant):
        for item in result.get("issues") or []:
            if item.get("severity") == "error" and not any(
                existing.get("code") == item.get("code")
                and existing.get("message") == item.get("message")
                for existing in issues
            ):
                issues.append(dict(item))
    status = "ok"
    if baseline.get("status") != "ok":
        status = str(baseline["status"])
    elif variant.get("status") != "ok":
        status = str(variant["status"])
    elif issues:
        status = "blocked"
    if status != "ok":
        return {
            "status": status,
            "issues": issues,
            "baseline": baseline,
            "variant": variant,
            "diff": None,
            "figures": None,
            "site": None,
            "yards": None,
            "artifacts": {},
        }
    diff = build_diff_report(baseline, variant, spec)
    # R2.4.23：堆场占用/平面渲染的 DataLinkError 转 blocked 状态返回
    # （fail-closed 带诊断），不向调用方抛未包装异常中断整批。
    try:
        yards = yard_occupancies(variant, payload, ids_doc)
    except DataLinkError as exc:
        return {
            "status": "blocked",
            "issues": issues + [_issue(exc.code, str(exc))],
            "baseline": baseline,
            "variant": variant,
            "diff": diff,
            "figures": None,
            "site": None,
            "yards": None,
            "artifacts": {},
        }
    try:
        site = render_site_plan(site_doc, variant)
    except DataLinkError as exc:
        return {
            "status": "blocked",
            "issues": issues + [_issue(exc.code, str(exc))],
            "baseline": baseline,
            "variant": variant,
            "diff": diff,
            "figures": None,
            "site": None,
            "yards": yards,
            "artifacts": {},
        }
    if site["status"] == "precise_check_failed":
        issues = issues + [
            _issue(
                "precise_geometry_failed",
                "精确几何复核发现越界/碰撞，见 site.issues",
                issues=site["issues"],
            )
        ]
        return {
            "status": "blocked",
            "issues": issues,
            "baseline": baseline,
            "variant": variant,
            "diff": diff,
            "figures": None,
            "site": site,
            "yards": yards,
            "artifacts": {},
        }
    # R2.4.23：校验所需图号 FIG-01～FIG-07 存在性，缺失时 blocked
    # （_build_artifacts 直接索引 metas 会抛 KeyError 中断整批）。
    _figure_ids = {f.get("figure_id") for f in _figure_meta(ids_doc, variant)}
    _required_figs = {f"FIG-0{i}" for i in range(1, 8)}
    _missing_figs = sorted(_required_figs - _figure_ids)
    if _missing_figs:
        return {
            "status": "blocked",
            "issues": issues + [
                _issue("figure_missing", f"ids_doc 缺少所需图号: {', '.join(_missing_figs)}")
            ],
            "baseline": baseline,
            "variant": variant,
            "diff": diff,
            "figures": None,
            "site": site,
            "yards": yards,
            "artifacts": {},
        }
    artifacts = _build_artifacts(ids_doc, baseline, variant, diff, yards, site)
    stale = find_stale_dates(baseline, variant, artifacts)
    if stale:
        return {
            "status": "blocked",
            "issues": issues + stale,
            "baseline": baseline,
            "variant": variant,
            "diff": diff,
            "figures": None,
            "site": site,
            "yards": yards,
            "artifacts": {},
        }
    return {
        "status": "ok",
        "issues": issues,
        "baseline": baseline,
        "variant": variant,
        "diff": diff,
        "figures": _figure_meta(ids_doc, variant),
        "site": site,
        "yards": yards,
        "artifacts": artifacts,
    }


def _summary(compiled: dict | None) -> dict | None:
    if not compiled:
        return None
    out: dict = {"status": compiled.get("status")}
    if compiled.get("work_packages"):
        out["contract"] = compiled["work_packages"]["contract"]
    if compiled.get("labor"):
        out["totals"] = compiled["labor"]["totals"]
    return out


def write_data_link_outputs(
    out_dir: Path,
    payload: dict,
    ids_doc: dict,
    site_doc: dict,
    spec: dict,
) -> dict:
    """构建并写入交付物；非 ok 写失败报告后抛错并清除旧成功产物。"""
    report = build_data_link(payload, ids_doc, site_doc, spec)
    out = Path(out_dir)
    (out / "variant").mkdir(parents=True, exist_ok=True)
    written_report = {
        "status": report["status"],
        "issues": report["issues"],
        "case_id": _text(payload.get("case_id")) if isinstance(payload, dict) else "",
        "baseline": _summary(report.get("baseline")),
        "variant": _summary(report.get("variant")),
        "diff": report.get("diff"),
        "figures": report.get("figures"),
        "site_status": (report.get("site") or {}).get("status"),
        "site_pending_items": (report.get("site") or {}).get("pending_items"),
        "yards": report.get("yards"),
    }
    (out / "report.json").write_text(
        json.dumps(written_report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if report["status"] != "ok":
        for stale in (out / "variant").glob("*"):
            if stale.is_file():
                stale.unlink()
        raise DataLinkError(
            str(report["status"]),
            "数据链路构建失败，失败状态已写入 report.json（不生成图件/正文产物）",
            {"issues": report["issues"]},
        )
    for rel, text in sorted(report["artifacts"].items()):
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(text), encoding="utf-8")
    return report
