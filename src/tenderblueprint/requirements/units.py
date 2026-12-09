"""默认计量单位表。

项目初始化时写入 data/units.json；用户可按项目增删。
禁止把不同量纲直接相加；换算因子仅在配置了 base_unit/factor_to_base 时使用。
"""

from __future__ import annotations

DEFAULT_UNITS: tuple[dict, ...] = (
    {"unit_id": "u-m", "symbol": "m", "aliases": ["米"], "dimension": "length", "base_unit": "m", "factor_to_base": 1},
    {"unit_id": "u-mm", "symbol": "mm", "aliases": ["毫米"], "dimension": "length", "base_unit": "m", "factor_to_base": 0.001},
    {"unit_id": "u-cm", "symbol": "cm", "aliases": ["厘米"], "dimension": "length", "base_unit": "m", "factor_to_base": 0.01},
    {"unit_id": "u-km", "symbol": "km", "aliases": ["千米", "公里"], "dimension": "length", "base_unit": "m", "factor_to_base": 1000},
    {"unit_id": "u-m2", "symbol": "m2", "aliases": ["m²", "平方米"], "dimension": "area", "base_unit": "m2", "factor_to_base": 1},
    {"unit_id": "u-mm2", "symbol": "mm2", "aliases": ["mm²", "平方毫米"], "dimension": "area", "base_unit": "m2", "factor_to_base": 0.000001},
    {"unit_id": "u-m3", "symbol": "m3", "aliases": ["m³", "立方米"], "dimension": "volume", "base_unit": "m3", "factor_to_base": 1},
    {"unit_id": "u-kg", "symbol": "kg", "aliases": ["千克", "公斤"], "dimension": "mass", "base_unit": "kg", "factor_to_base": 1},
    {"unit_id": "u-t", "symbol": "t", "aliases": ["吨"], "dimension": "mass", "base_unit": "kg", "factor_to_base": 1000},
    {"unit_id": "u-g", "symbol": "g", "aliases": ["克"], "dimension": "mass", "base_unit": "kg", "factor_to_base": 0.001},
    {"unit_id": "u-workday", "symbol": "工作日", "aliases": ["工日"], "dimension": "time", "base_unit": "工作日", "factor_to_base": 1},
    {"unit_id": "u-calday", "symbol": "日历天", "aliases": ["天"], "dimension": "time", "base_unit": "日历天", "factor_to_base": 1},
    {"unit_id": "u-hour", "symbol": "h", "aliases": ["小时"], "dimension": "time", "base_unit": "h", "factor_to_base": 1},
    {"unit_id": "u-piece", "symbol": "个", "aliases": ["只"], "dimension": "count", "base_unit": "个", "factor_to_base": 1},
    {"unit_id": "u-set", "symbol": "套", "aliases": ["组"], "dimension": "count", "base_unit": "套", "factor_to_base": 1},
    {"unit_id": "u-unit", "symbol": "台", "aliases": [], "dimension": "count", "base_unit": "台", "factor_to_base": 1},
    {"unit_id": "u-item", "symbol": "项", "aliases": [], "dimension": "count", "base_unit": "项", "factor_to_base": 1},
    {"unit_id": "u-branch", "symbol": "根", "aliases": ["支"], "dimension": "count", "base_unit": "根", "factor_to_base": 1},
    {"unit_id": "u-block", "symbol": "块", "aliases": [], "dimension": "count", "base_unit": "块", "factor_to_base": 1},
    {"unit_id": "u-cny", "symbol": "元", "aliases": ["人民币"], "dimension": "currency", "base_unit": "元", "factor_to_base": 1},
    {"unit_id": "u-wan-cny", "symbol": "万元", "aliases": [], "dimension": "currency", "base_unit": "元", "factor_to_base": 10000},
    {"unit_id": "u-kw", "symbol": "kW", "aliases": ["千瓦"], "dimension": "power", "base_unit": "kW", "factor_to_base": 1},
    {"unit_id": "u-m3h", "symbol": "m3/h", "aliases": ["m³/h"], "dimension": "flow", "base_unit": "m3/h", "factor_to_base": 1},
    {"unit_id": "u-mpa", "symbol": "MPa", "aliases": ["兆帕"], "dimension": "pressure", "base_unit": "MPa", "factor_to_base": 1},
    {"unit_id": "u-c", "symbol": "℃", "aliases": ["摄氏度"], "dimension": "temperature", "base_unit": "℃", "factor_to_base": 1},
)


def default_units() -> list[dict]:
    return [dict(item) for item in DEFAULT_UNITS]
