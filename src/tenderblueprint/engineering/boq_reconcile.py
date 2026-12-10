"""BoQ 跨单位换算对账最小切片（Python API，无新增 CLI）。

只消费已登记的结构化数据 `data/boq_items.json` 与 `data/units.json`，
做确定性对账：

- 数量一律用 `Decimal(str(value))` 解析并运算，拒绝布尔、字符串、
  NaN/Infinity 与负数；数量缺失显式报告，不当作零。
- 单位按 symbol 或 aliases 在 units.json 中解析；未知单位、缺失或
  非正 `factor_to_base` 显式报告，不得默认因子 1（因子必须明确给出；
  基准单位自身也须显式给出因子，例如 1）。
- 同编码按规范化编码分组：NFKC + 去首尾空白（NFKC 同时完成全角转
  半角），仅用于分组，报告中保留原始 code。名称同理规范化，
  仅用于重复判断。
- 同组可换算条件：全部条目数量有效、单位已登记、因子有效，
  且量纲一致、基准单位一致。满足时逐项换算到基准单位并汇总；
  量纲或基准单位不一致时报告 `dimension_conflict` 并禁止求和
  （`total_in_base` 为 null，给出原因）；其余不可换算情形组状态
  为 `blocked`，同样不汇总。
- 编码重复不一概当错误：同编码不同区域记 `multi_zone_split`
  （info，允许拆分）；同编码+区域+单位+规范化名称+数量完全一致
  记 `duplicate_exact`（warning，怀疑重复录入）；同编码+区域+
  单位但数量不同记 `quantity_conflict`（error）。

输入只读；报告写 `analysis/boq-reconciliation.json`（原子写入，
先清理旧报告）。明确不在本切片内：清单表结构解析、图纸对账、
汇总行对账（见 `NOT_IMPLEMENTED` 与 ADR-0029）。
"""

from __future__ import annotations

import hashlib
import math
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..schema import RegistryError, load_registry_data
from ..workflow.state import ProjectLock, atomic_write_json, load_state, utc_now

REPORT_NAME = "boq-reconciliation.json"

NOT_IMPLEMENTED = (
    "boq_table_structure_parsing",
    "drawing_quantity_reconciliation",
    "summary_row_reconciliation",
)

_SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


class BoQReconcileError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _normalize_text(value: object) -> str:
    """NFKC 规范化并去首尾空白；NFKC 同时完成保守的全角转半角折叠。"""
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    return unicodedata.normalize("NFKC", text).strip()


def _decimal_from_number(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return dec if dec.is_finite() else None


def _json_number(value: Decimal) -> int | float:
    """内部 Decimal 运算结果在报告边界转为 JSON 数字（不参与后续计算）。

    整数写为 int，其余写为 float；乘法/加法全程在 Decimal 内完成，
    不使用浮点运算。
    """
    if value == 0:
        return 0
    normalized = value.normalize()
    if normalized == normalized.to_integral_value():
        return int(normalized)
    return float(normalized)


def _decimal_key(value: Decimal) -> str:
    if value == 0:
        return "0"
    return str(value.normalize())


def _file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_required(root: Path, filename: str, schema_name: str, missing_code: str) -> dict:
    path = root / "data" / filename
    if not path.is_file():
        raise BoQReconcileError(
            missing_code,
            f"登记文件不存在: data/{filename}",
            {"path": f"data/{filename}"},
        )
    try:
        return load_registry_data(path, schema_name, required=True)
    except RegistryError as exc:
        raise BoQReconcileError(exc.code, str(exc), dict(exc.details)) from exc


def _parse_quantity(item: dict) -> tuple[Decimal | None, str | None]:
    """返回 (Decimal, None) 或 (None, 问题码)。"""
    if "quantity" not in item or item.get("quantity") is None:
        return None, "quantity_missing"
    raw = item.get("quantity")
    if isinstance(raw, bool) or isinstance(raw, str) or not isinstance(
        raw, (int, float, Decimal)
    ):
        return None, "invalid_quantity"
    dec = _decimal_from_number(raw)
    if dec is None or dec < 0:
        return None, "invalid_quantity"
    return dec, None


def _parse_factor(unit_record: dict) -> Decimal | None:
    if not unit_record.get("factor_present"):
        return None
    dec = _decimal_from_number(unit_record.get("factor_raw"))
    if dec is None or dec <= 0:
        return None
    return dec


def _unit_index(units: list[dict]) -> dict[str, dict]:
    """规范化 token（symbol/aliases）-> 单位记录；重复 token 保留先登记项。"""
    index: dict[str, dict] = {}
    for unit in units:
        if not isinstance(unit, dict):
            continue
        symbol = unit.get("symbol")
        if not isinstance(symbol, str) or not symbol.strip():
            continue
        record = {
            "unit_id": str(unit.get("unit_id") or ""),
            "symbol": symbol.strip(),
            "dimension": str(unit.get("dimension") or "").strip(),
            "base_unit": str(unit.get("base_unit") or "").strip(),
            "factor_present": "factor_to_base" in unit
            and unit.get("factor_to_base") is not None,
            "factor_raw": unit.get("factor_to_base"),
        }
        tokens = [symbol]
        aliases = unit.get("aliases")
        if isinstance(aliases, list):
            tokens.extend(a for a in aliases if isinstance(a, str))
        for token in tokens:
            key = _normalize_text(token)
            if key and key not in index:
                index[key] = record
    return index


def _issue(
    severity: str,
    code: str,
    message: str,
    item_ids: list[str],
    boq_code: str,
    zone: str,
    **extra: object,
) -> dict:
    issue: dict = {
        "severity": severity,
        "code": code,
        "boq_code": boq_code,
        "item_ids": list(item_ids),
        "zone": zone,
        "message": message,
    }
    issue.update(extra)
    return issue


def reconcile_boq(project_dir: Path, write_report: bool = True) -> dict:
    """对 data/boq_items.json 与 data/units.json 做跨单位换算对账。

    文件缺失抛 `BoQReconcileError`（`boq_missing`/`units_missing`）；
    坏 JSON/结构/schema 错误沿用 RegistryError 码以 BoQReconcileError
    抛出。合法空清单返回零条目报告，不与缺失混淆。
    """
    root = project_dir.expanduser().resolve()
    report_path = root / "analysis" / REPORT_NAME
    with ProjectLock(root, purpose="boq-reconcile"):
        load_state(root)
        # 先清理旧报告，避免失败时旧产物被误认为本次结果。
        if report_path.is_file():
            report_path.unlink()

        boq_reg = _load_required(root, "boq_items.json", "boq_item", "boq_missing")
        units_reg = _load_required(root, "units.json", "unit", "units_missing")
        boq_items = boq_reg["items"]
        units = units_reg["items"]
        unit_index = _unit_index(units)

        issues: list[dict] = []
        parsed: list[dict] = []

        for position, item in enumerate(boq_items):
            if not isinstance(item, dict):
                raise BoQReconcileError(
                    "registry_schema",
                    "data/boq_items.json 条目必须是 JSON 对象",
                    {"errors": [f"[{position}] 条目不是对象"]},
                )
            item_id = str(item.get("item_id") or "")
            raw_code_obj = item.get("code")
            raw_code = raw_code_obj if isinstance(raw_code_obj, str) else (
                "" if raw_code_obj is None else str(raw_code_obj)
            )
            code_norm = _normalize_text(raw_code)
            zone_norm = _normalize_text(item.get("area"))
            name_norm = _normalize_text(item.get("description"))
            raw_unit_obj = item.get("unit")
            raw_unit = raw_unit_obj.strip() if isinstance(raw_unit_obj, str) else ""

            quantity, quantity_code = _parse_quantity(item)
            unit_record = unit_index.get(_normalize_text(raw_unit))
            factor: Decimal | None = None
            if unit_record is not None:
                factor = _parse_factor(unit_record)

            if quantity_code == "quantity_missing":
                issues.append(
                    _issue(
                        "error",
                        "quantity_missing",
                        f"清单项 {item_id} 缺少数量（quantity 缺失或为空），无法换算，不按零计算",
                        [item_id],
                        code_norm,
                        zone_norm,
                    )
                )
            elif quantity_code == "invalid_quantity":
                issues.append(
                    _issue(
                        "error",
                        "invalid_quantity",
                        f"清单项 {item_id} 数量无效（须为非负有限数，布尔/字符串/NaN/Infinity/负数均拒绝）",
                        [item_id],
                        code_norm,
                        zone_norm,
                    )
                )

            if unit_record is None:
                issues.append(
                    _issue(
                        "error",
                        "unknown_unit",
                        f"清单项 {item_id} 单位 {raw_unit or '(空)'} 未在 data/units.json 登记，无法换算",
                        [item_id],
                        code_norm,
                        zone_norm,
                    )
                )
            elif factor is None:
                issues.append(
                    _issue(
                        "error",
                        "missing_factor",
                        f"清单项 {item_id} 单位 {unit_record['symbol']} 缺少有效 factor_to_base"
                        "（须明确给出正数因子，不得默认 1）",
                        [item_id],
                        code_norm,
                        zone_norm,
                    )
                )
            elif not unit_record["base_unit"]:
                issues.append(
                    _issue(
                        "error",
                        "missing_factor",
                        f"清单项 {item_id} 单位 {unit_record['symbol']} 缺少 base_unit，无法确定换算基准",
                        [item_id],
                        code_norm,
                        zone_norm,
                    )
                )
                factor = None

            convertible = (
                quantity is not None
                and unit_record is not None
                and factor is not None
                and bool(unit_record["base_unit"])
            )
            group_key = code_norm if code_norm else f"\x00no-code:{item_id}:{position}"
            parsed.append(
                {
                    "index": position,
                    "item_id": item_id,
                    "raw_code": raw_code,
                    "code_norm": code_norm,
                    "group_key": group_key,
                    "zone": zone_norm,
                    "name_norm": name_norm,
                    "raw_unit": raw_unit,
                    "canonical_unit": (
                        unit_record["symbol"] if unit_record is not None else raw_unit
                    ),
                    "dimension": unit_record["dimension"] if unit_record else "",
                    "base_unit": unit_record["base_unit"] if unit_record else "",
                    "quantity": quantity,
                    "factor": factor,
                    "convertible": convertible,
                }
            )

        parsed.sort(key=lambda r: (r["item_id"], r["index"]))

        groups_map: dict[str, list[dict]] = {}
        for record in parsed:
            groups_map.setdefault(record["group_key"], []).append(record)

        groups: list[dict] = []
        for group_key, records in groups_map.items():
            records = sorted(records, key=lambda r: (r["item_id"], r["index"]))
            first = records[0]
            code_norm = first["code_norm"]
            item_ids = [r["item_id"] for r in records]
            unit_values = sorted({r["raw_unit"] for r in records if r["raw_unit"]})
            known_dimensions = sorted(
                {r["dimension"] for r in records if r["dimension"]}
            )
            convertible_records = [r for r in records if r["convertible"]]
            conv_dimensions = sorted(
                {r["dimension"] for r in convertible_records if r["dimension"]}
            )
            conv_bases = sorted(
                {r["base_unit"] for r in convertible_records if r["base_unit"]}
            )

            conversions: list[dict] = []
            total: Decimal | None = None
            reason: str | None = None
            dimension_out: str | None = (
                conv_dimensions[0] if len(conv_dimensions) == 1 else None
            )
            base_out: str | None = conv_bases[0] if len(conv_bases) == 1 else None

            if len(conv_dimensions) > 1 or len(conv_bases) > 1:
                status = "dimension_conflict"
                dimension_out = (
                    conv_dimensions[0] if len(conv_dimensions) == 1 else None
                )
                base_out = base_out if len(conv_bases) == 1 else None
                if len(conv_dimensions) > 1:
                    reason = (
                        f"同编码含多种量纲（{'、'.join(conv_dimensions)}），"
                        "不同量纲禁止求和"
                    )
                else:
                    reason = (
                        f"同编码同量纲但基准单位不一致（{'、'.join(conv_bases)}），禁止求和"
                    )
                zones_sorted = sorted({r["zone"] for r in records if r["zone"]})
                issues.append(
                    _issue(
                        "error",
                        "dimension_conflict",
                        f"编码 {code_norm or first['raw_code']} 量纲/基准冲突：{reason}",
                        sorted(r["item_id"] for r in convertible_records),
                        code_norm,
                        "",
                        zones=zones_sorted,
                        dimensions=conv_dimensions,
                        base_units=conv_bases,
                    )
                )
            elif any(not r["convertible"] for r in records):
                status = "blocked"
                if len(known_dimensions) == 1:
                    dimension_out = known_dimensions[0]
                blocked_count = sum(1 for r in records if not r["convertible"])
                reason = (
                    f"组内 {blocked_count} 项无法换算"
                    "（数量缺失/无效、未知单位或缺换算因子），总计不完整，禁止汇总"
                )
            else:
                status = "converted"
                total_dec = Decimal(0)
                for record in records:
                    converted = record["quantity"] * record["factor"]
                    total_dec += converted
                    conversions.append(
                        {
                            "item_id": record["item_id"],
                            "original_unit": record["raw_unit"],
                            "original_quantity": _json_number(record["quantity"]),
                            "factor": _json_number(record["factor"]),
                            "base_unit": record["base_unit"],
                            "converted_quantity": _json_number(converted),
                        }
                    )
                total = total_dec

            groups.append(
                {
                    "code": first["raw_code"],
                    "normalized_code": code_norm,
                    "units": unit_values,
                    "dimension": dimension_out,
                    "base_unit": base_out,
                    "total_in_base": _json_number(total) if total is not None else None,
                    "conversions": conversions,
                    "status": status,
                    "reason": reason,
                    "item_ids": item_ids,
                }
            )

            # 重复/拆分语义仅对有编码的组判断；无编码条目各自成组，不相互比较。
            if not code_norm:
                continue

            zones_sorted = sorted({r["zone"] for r in records if r["zone"]})
            if len(zones_sorted) >= 2:
                issues.append(
                    _issue(
                        "info",
                        "multi_zone_split",
                        f"编码 {code_norm} 分布于多个区域（{'、'.join(zones_sorted)}），"
                        "记为允许的区域拆分，不作错误",
                        sorted(r["item_id"] for r in records if r["zone"]),
                        code_norm,
                        "",
                        zones=zones_sorted,
                    )
                )

            quantity_ok_records = [r for r in records if r["quantity"] is not None]

            duplicate_map: dict[tuple, list[dict]] = {}
            for record in quantity_ok_records:
                key = (
                    record["zone"],
                    record["canonical_unit"],
                    record["name_norm"],
                    _decimal_key(record["quantity"]),
                )
                duplicate_map.setdefault(key, []).append(record)
            for (zone, unit_symbol, _name, _qty_key), members in sorted(
                duplicate_map.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2], kv[0][3])
            ):
                if len(members) >= 2:
                    issues.append(
                        _issue(
                            "warning",
                            "duplicate_exact",
                            f"编码 {code_norm} 在区域 {zone or '(未填)'}、单位 {unit_symbol} 下"
                            "条目完全一致（名称与数量相同），怀疑重复录入",
                            sorted(r["item_id"] for r in members),
                            code_norm,
                            zone,
                        )
                    )

            conflict_map: dict[tuple, list[dict]] = {}
            for record in quantity_ok_records:
                key = (record["zone"], record["canonical_unit"])
                conflict_map.setdefault(key, []).append(record)
            for (zone, unit_symbol), members in sorted(conflict_map.items()):
                distinct_quantities = {
                    _decimal_key(r["quantity"]) for r in members
                }
                if len(members) >= 2 and len(distinct_quantities) > 1:
                    issues.append(
                        _issue(
                            "error",
                            "quantity_conflict",
                            f"编码 {code_norm} 在区域 {zone or '(未填)'}、单位 {unit_symbol}"
                            "下数量不一致，需核对该区域该单位的工程量",
                            sorted(r["item_id"] for r in members),
                            code_norm,
                            zone,
                        )
                    )

        groups.sort(
            key=lambda g: (
                g["normalized_code"],
                g["code"],
                g["item_ids"][0] if g["item_ids"] else "",
            )
        )
        issues.sort(
            key=lambda i: (
                _SEVERITY_ORDER.get(i["severity"], 99),
                i["code"],
                i["boq_code"],
                i["zone"],
                tuple(i["item_ids"]),
                i["message"],
            )
        )

        def count_code(code: str) -> int:
            return sum(1 for i in issues if i["code"] == code)

        report = {
            "generated_at": utc_now(),
            "summary": {
                "items": len(parsed),
                "groups": len(groups),
                "converted_groups": sum(1 for g in groups if g["status"] == "converted"),
                "dimension_conflicts": count_code("dimension_conflict"),
                "missing_factors": count_code("missing_factor"),
                "unknown_units": count_code("unknown_unit"),
                "duplicate_exact": count_code("duplicate_exact"),
                "multi_zone_splits": count_code("multi_zone_split"),
                "quantity_conflicts": count_code("quantity_conflict"),
                "errors": sum(1 for i in issues if i["severity"] == "error"),
                "warnings": sum(1 for i in issues if i["severity"] == "warning"),
            },
            "issues": issues,
            "groups": groups,
            "sources": {
                "boq_items.json": _file_sha256(root / "data" / "boq_items.json"),
                "units.json": _file_sha256(root / "data" / "units.json"),
            },
            "not_implemented": list(NOT_IMPLEMENTED),
        }

        if write_report:
            atomic_write_json(report_path, report)
        return report
