"""国标型钢/管材/常用材料库（C2）：JSON 数据 + 查询选型 API。

数据文件位于 engineering/data/*.json（UTF-8）。工字/H 型钢按
GB/T 706-2016 / GB/T 11263-2017 原表（Ix/Wx/Iy/Wy/ix/iy 标称值互校）；
角钢 Wx 按最大形心距 (h-z0)；圆管/矩形管为标准外形尺寸、截面特性按
空心公式由外形壁厚派生（weight=0.785*A、Wx=Ix/(h/2)、ix=sqrt(Ix/A)）。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"


def _load(name: str) -> dict:
    path = DATA_DIR / name
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def _sections_doc() -> dict:
    return _load("steel_sections.json")


@lru_cache(maxsize=4)
def _materials_doc() -> dict:
    return _load("construction_materials.json")


def _all_sections() -> list[dict]:
    return list(_sections_doc().get("sections") or [])


def _normalize_spec(spec: str) -> str:
    """归一化常见写法：去空白、全角乘号转 x、直径记号 phi/Φ/φ 后接数字映射为 P 前缀。

    真实招采文件常把脚手架管写成 phi48x3.5 / Φ48×3.5，库内标准写法为
    P48.3x3.6 等；仅做写法归一，不做数值外推：归一后仍按库内规格精确匹配，
    命不中即抛错，不插值冒充标准值。
    """
    import re

    text = str(spec).strip()
    text = text.replace("×", "x").replace("✕", "x").replace("*", "x")
    text = re.sub(r"\s+", "", text)
    m = re.fullmatch(r"(?:phi|Φ|φ|ø|Ø)\s*(\d+(?:\.\d+)?)\s*[xX]\s*(\d+(?:\.\d+)?)", text, re.IGNORECASE)
    if m:
        od, wall = m.group(1), m.group(2)
        # phi48 -> P48.3：脚手架钢管外径标称 48.3；壁厚按库内最接近的收录值由精确匹配决定，
        # 这里只输出 P 式标准名，命不中再抛错（不静默改规格）。
        if od == "48":
            od = "48.3"
        return f"P{od}x{wall}"
    if text.lower().startswith("phi"):
        rest = text[3:]
        return "P" + rest
    return text


def get_section(spec: str) -> dict:
    """按规格名查询型钢；先精确匹配，再按常见写法归一后匹配，未找到抛 KeyError。"""
    if not isinstance(spec, str) or not spec.strip():
        raise KeyError(f"非法 spec: {spec!r}")
    sections = _all_sections()
    for s in sections:
        if s.get("spec") == spec:
            return dict(s)
    normalized = _normalize_spec(spec)
    if normalized != spec:
        for s in sections:
            if s.get("spec") == normalized:
                return dict(s)
    raise KeyError(f"未找到型钢规格: {spec}")


def list_sections(family: str | None = None) -> list[dict]:
    out = _all_sections()
    if family is not None:
        out = [s for s in out if s.get("family") == family]
    return [dict(s) for s in out]


def select_min_section(family: str, *, min_wx=None, min_ix=None, min_area=None) -> dict | None:
    """在 family 内按最轻单重选满足 min_wx/min_ix/min_area 的最小型钢；无则 None。"""
    cands = list_sections(family)
    def ok(s: dict) -> bool:
        if min_wx is not None and not (s.get("Wx_cm3") or 0) >= min_wx:
            return False
        if min_ix is not None and not (s.get("Ix_cm4") or 0) >= min_ix:
            return False
        if min_area is not None and not (s.get("A_cm2") or 0) >= min_area:
            return False
        return True
    good = [s for s in cands if ok(s)]
    if not good:
        return None
    return min(good, key=lambda s: s.get("weight_kg_m") or float("inf"))


def get_steel_grade(grade: str, thickness_mm: float = 16.0) -> dict:
    """查钢材牌号设计值（GB 50017-2017 厚度分组 f/fv/E）。"""
    if isinstance(thickness_mm, bool) or not isinstance(thickness_mm, (int, float)):
        raise ValueError("thickness_mm 必须为数")
    import math as _math
    if not _math.isfinite(float(thickness_mm)) or float(thickness_mm) <= 0:
        raise ValueError("thickness_mm 必须为正有限数")
    doc = _materials_doc()
    entry = (doc.get("steel_grades") or {}).get(grade)
    if entry is None:
        raise KeyError(f"未知钢材牌号: {grade}")
    for grp in entry.get("thickness_groups") or []:
        lo = grp.get("t_min_mm", 0)
        hi = grp.get("t_max_mm", float("inf"))
        if lo < thickness_mm <= hi or (lo == 0 and thickness_mm <= hi):
            return {**entry, "f_MPa": grp.get("f_MPa"), "fv_MPa": grp.get("fv_MPa")}
    raise ValueError(f"厚度 {thickness_mm} 超出 {grade} 分组范围")


def get_concrete_grade(grade: str) -> dict:
    doc = _materials_doc()
    entry = (doc.get("concrete_grades") or {}).get(grade)
    if entry is None:
        raise KeyError(f"未知混凝土等级: {grade}")
    return dict(entry)


def get_timber(spec: str) -> dict:
    doc = _materials_doc()
    entry = (doc.get("timber_plywood") or {}).get(spec)
    if entry is None:
        raise KeyError(f"未知木方/胶合板规格: {spec}")
    return dict(entry)


def get_tie_bolt(spec: str) -> dict:
    doc = _materials_doc()
    entry = (doc.get("tie_bolts") or {}).get(spec)
    if entry is None:
        raise KeyError(f"未知对拉螺栓: {spec}")
    return dict(entry)


def get_wire_rope(diameter_mm: float, construction: str = "6x19W") -> dict:
    """钢丝绳最小破断拉力（GB/T 20118，1770 MPa）。"""
    if isinstance(diameter_mm, bool) or not isinstance(diameter_mm, (int, float)):
        raise ValueError("diameter_mm 必须为数")
    import math as _math
    if not _math.isfinite(float(diameter_mm)) or float(diameter_mm) <= 0:
        raise ValueError("diameter_mm 必须为正有限数")
    doc = _materials_doc()
    table = (doc.get("wire_ropes") or {}).get(construction) or {}
    # 键为直径字符串；精确匹配优先，否则抛错（不插值冒充标准值）。
    key = str(int(diameter_mm)) if float(diameter_mm).is_integer() else str(diameter_mm)
    entry = table.get(key)
    if entry is None:
        raise KeyError(f"未收录直径 {diameter_mm}mm {construction} 钢丝绳")
    return dict(entry)


def get_cable_spec(section_mm2: float, conductor: str = "Cu") -> dict:
    """铜/铝芯电力电缆载流量与 R0/X0（YJV/VV 常用段，近似工程值见 JSON note）。"""
    if isinstance(section_mm2, bool) or not isinstance(section_mm2, (int, float)):
        raise ValueError("section_mm2 必须为数")
    import math as _math
    if not _math.isfinite(float(section_mm2)) or float(section_mm2) <= 0:
        raise ValueError("section_mm2 必须为正有限数")
    doc = _materials_doc()
    table = (doc.get("cables") or {}).get(conductor) or {}
    key = str(int(section_mm2)) if float(section_mm2).is_integer() else str(section_mm2)
    entry = table.get(key)
    if entry is None:
        raise KeyError(f"未收录截面 {section_mm2}mm2 {conductor} 电缆")
    return dict(entry)


__all__ = [
    "DATA_DIR",
    "get_section",
    "list_sections",
    "select_min_section",
    "get_steel_grade",
    "get_concrete_grade",
    "get_timber",
    "get_tie_bolt",
    "get_wire_rope",
    "get_cable_spec",
]
