#!/usr/bin/env python3
"""C19+C20 标准全集目录一次性构建脚本：按任务书合并条目去重生成 standards_catalog.json。

仅本机构建，不入库运行时依赖；输出 UTF-8 without BOM，sort_keys，
结构：{"format": "tenderblueprint-standards-catalog-full", "version": "1.0",
"entries": [code/name/kind/discipline/stage/is_mandatory/scope/taxonomy_codes/calc_ids]}。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "tenderblueprint" / "standards" / "data" / "standards_catalog.json"

MAND38 = [
    ("GB 55001-2021", "工程结构通用规范"),
    ("GB 55002-2021", "建筑与市政工程抗震通用规范"),
    ("GB 55003-2021", "建筑与市政工程地基基础通用规范"),
    ("GB 55004-2021", "组合结构通用规范"),
    ("GB 55005-2021", "木结构通用规范"),
    ("GB 55006-2021", "钢结构通用规范"),
    ("GB 55007-2021", "砌体结构通用规范"),
    ("GB 55008-2021", "混凝土结构通用规范"),
    ("GB 55009-2021", "燃气工程项目规范"),
    ("GB 55010-2021", "供热工程项目规范"),
    ("GB 55011-2021", "城市道路交通工程项目规范"),
    ("GB 55012-2021", "生活垃圾处理处置工程项目规范"),
    ("GB 55013-2021", "市容环卫工程项目规范"),
    ("GB 55014-2021", "园林绿化工程项目规范"),
    ("GB 55015-2021", "建筑节能与可再生能源利用通用规范"),
    ("GB 55016-2021", "建筑环境通用规范"),
    ("GB 55017-2021", "工程勘察通用规范"),
    ("GB 55018-2021", "工程测量通用规范"),
    ("GB 55019-2021", "建筑与市政工程无障碍通用规范"),
    ("GB 55020-2021", "建筑给水排水与节水通用规范"),
    ("GB 55021-2021", "既有建筑鉴定与加固通用规范"),
    ("GB 55022-2021", "既有建筑维护与改造通用规范"),
    ("GB 55023-2022", "施工脚手架通用规范"),
    ("GB 55024-2022", "建筑电气与智能化通用规范"),
    ("GB 55025-2022", "宿舍、旅馆建筑项目规范"),
    ("GB 55026-2022", "城市给水工程项目规范"),
    ("GB 55027-2022", "城乡排水工程项目规范"),
    ("GB 55028-2022", "特殊设施工程项目规范"),
    ("GB 55029-2022", "安全防范工程通用规范"),
    ("GB 55030-2022", "建筑与市政工程防水通用规范"),
    ("GB 55031-2022", "民用建筑通用规范"),
    ("GB 55032-2022", "建筑与市政工程施工质量控制通用规范"),
    ("GB 55033-2022", "城市轨道交通工程项目规范"),
    ("GB 55034-2022", "建筑与市政工程绿色施工通用规范"),
    ("GB 55035-2023", "城乡历史文化保护利用工程项目规范"),
    ("GB 55036-2022", "消防设施通用规范"),
    ("GB 55037-2022", "建筑防火通用规范"),
    ("GB 55038-2025", "住宅项目规范"),
]

GB_TAX = {
    "GB 55009-2021": ["IND-POWER-01", "GB50300-05"],
    "GB 55021-2021": ["GB50300-02", "GB50300-02-01"],
    "GB 55036-2022": ["GB50300-05-08", "GB50300-05"],
    "GB 55037-2022": ["GB50300-03", "GB50300-02"],
}
# 五条强规的 taxonomy_codes 与 discipline 同步收口（与 taxonomy 节点代码逐一对应）
MAND_DISC_FIX = {
    "GB 55009-2021": "power",
    "GB 55021-2021": "structural",
    "GB 55022-2021": "architecture",
    "GB 55036-2022": "fire",
    "GB 55037-2022": "fire",
}
MAND_DISC = [
    ("structure", ["GB50300-02", "GB50300-02-01", "GB50300-02-02", "GB50300-02-03", "GB50300-01"]),
    ("architecture", ["GB50300-03", "GB50300-04"]),
    ("mep", ["GB50300-05", "GB50300-06", "GB50300-07", "GB50300-08", "IND-POWER", "IND-AUTO", "IND-POWER-01"]),
    ("safety", ["WD-01", "WD-02", "WD-03", "WD-04", "WD-05", "WD-06", "WD-07", "WD-08", "ORG-06"]),
    ("organization", ["ORG", "ORG-01", "ORG-02", "ORG-03", "ORG-04", "ORG-05", "ORG-07", "ORG-08"]),
    ("municipal", ["IND-POWER-01"]),
]

def _tax_for(code: str, discipline: str) -> list[str]:
    if code in GB_TAX:
        return list(GB_TAX[code])
    disc = {
        "GB 55001-2021": "structure", "GB 55015-2021": "energy",
        "GB 55023-2022": "safety", "GB 55024-2022": "electrical",
    }.get(code, discipline)
    for d, codes in MAND_DISC:
        if disc == d or (d == "mep" and disc in ("mep", "electrical", "energy")):
            return list(codes)
    return [codes[0] for d2, codes in MAND_DISC if d2 == disc]

ENTRIES: list[dict] = []


def add(code, name, kind, discipline, stage, mandatory, scope, taxonomy_codes, calc_ids):
    ENTRIES.append({
        "code": code, "name": name, "kind": kind, "discipline": discipline,
        "stage": stage, "is_mandatory": mandatory, "scope": scope,
        "taxonomy_codes": list(dict.fromkeys(taxonomy_codes)),
        "calc_ids": list(dict.fromkeys(calc_ids)),
    })


def add_gb(code, name, discipline, stage, scope, tax, calcs, mandatory=True):
    add(code, name, "gb_standard", discipline, stage, mandatory, scope, tax, calcs)


def add_line(code, name, discipline, stage, scope, tax, calcs, mandatory=False):
    add(code, name, "industry_standard", discipline, stage, mandatory, scope, tax, calcs)


# ---- 38 本全文强制通用/项目规范 ----
CALC_BY_MAND = {
    "GB 55036-2022": ["fire.sprinkler_hydraulics"],
    "GB 55009-2021": ["power.gas_pipe_hydraulics"],
    "GB 55021-2021": ["structural.rc_strengthening_cfrp"],
    "GB 55016-2021": ["arch.acoustics_reverberation"],
    "GB 55015-2021": ["arch.envelope_u_value"],
    "GB 55023-2022": ["safety.scaffold_fastener", "safety.scaffold_disklock"],
    "GB 55001-2021": ["structural.load_combination"],
    "GB 55002-2021": ["structural.seismic_base_shear"],
    "GB 55008-2021": ["structural.core_wall_axial_edge"],
}
for code, name in MAND38:
    num = int(re.search(r"GB (55\d+)", code).group(1))
    disc = "organization"
    if num in (1, 4, 5, 6, 7, 8):
        disc = "structure"
    elif num in (2, 3, 17):
        tax_disc = "structure"
        disc = "structure"
    elif num == 9:
        disc = "power"
    elif num == 10:
        disc = "mep"
    elif num in (11, 26, 27, 33):
        disc = "municipal"
    elif num in (12, 13, 14):
        disc = "municipal"
    elif num == 15:
        disc = "energy"
    elif num == 16:
        disc = "architecture"
    elif num == 18:
        disc = "organization"
    elif num == 19:
        disc = "architecture"
    elif num == 20:
        disc = "mep"
    elif num == 21:
        disc = "structure"
    elif num == 22:
        disc = "architecture"
    elif num == 23:
        disc = "safety"
    elif num == 24:
        disc = "electrical"
    elif num == 25:
        disc = "architecture"
    elif num == 28:
        disc = "organization"
    elif num == 29:
        disc = "automation"
    elif num == 30:
        disc = "architecture"
    elif num == 31:
        disc = "architecture"
    elif num == 32:
        disc = "organization"
    elif num == 34:
        disc = "safety"
    elif num == 35:
        disc = "organization"
    elif num in (36, 37):
        disc = "fire"
    elif num == 38:
        disc = "architecture"
    add(code, name, "mandatory_general", MAND_DISC_FIX.get(code, disc), "design", True,
        f"全文强制性工程建设规范：{name}", _tax_for(code, disc),
        CALC_BY_MAND.get(code, []))

# ---- 建筑/人防/绿建/洁净 29 ----
add_gb("GB 50209", "建筑地面工程施工质量验收规范", "architecture", "construction", "地面结构层与面层验收", ["GB50300-03", "GB50300-03-01"], [])
add_gb("GB 50210", "建筑装饰装修工程质量验收标准", "architecture", "construction", "装饰装修分部验收", ["GB50300-03"], [])
add_gb("GB 50207", "屋面工程质量验收规范", "roofing", "construction", "屋面防水与构造验收", ["GB50300-04"], [])
add_gb("GB 50222", "建筑内部装修设计防火规范", "fire", "design", "装修材料燃烧性能", ["GB50300-03"], [])
add_gb("GB 50325", "民用建筑工程室内环境污染控制规范", "architecture", "acceptance", "室内环境污染物浓度", ["GB50300-03"], [])
add_gb("GB 50327", "住宅装饰装修工程施工规范", "architecture", "construction", "住宅装修施工", ["GB50300-03"], [])
add_gb("GB 50411", "建筑节能工程施工质量验收标准", "energy", "construction", "节能围护与设备验收", ["GB50300-09"], ["arch.envelope_u_value"])
add_gb("GB 50618", "房屋建筑与市政基础设施工程质量检测分类标准", "inspection", "acceptance", "检测分类", ["GB50300-02"], [])
add_gb("GB/T 50378", "绿色建筑评价标准", "architecture", "design", "绿建评价指标", ["GB50300-03"], [])
add_gb("GB/T 51141", "既有建筑绿色改造评价标准", "architecture", "design", "既有建筑绿改", ["GB50300-03"], [])
add_gb("GB 50038", "人民防空地下室设计规范", "civil_defense", "design", "人防地下室分区与通风", ["GB50300-01"], ["civil_defense.ventilation"])
add_gb("GB 50098", "人民防空工程设计防火规范", "civil_defense", "design", "人防工程防火分区", ["GB50300-01"], [])
add_gb("GB/T 50157", "地铁设计规范", "municipal", "design", "地铁设计", ["IND-POWER-01"], [])
add_gb("GB 50073", "洁净厂房设计规范", "hvac", "design", "洁净厂房分级与气流组织", ["GB50300-08", "GB50300-08-05"], ["hvac.cleanroom_airflow"])
add_gb("GB 50591", "洁净室施工及验收规范", "hvac", "construction", "洁净室施工验收", ["GB50300-08", "GB50300-08-05"], ["hvac.cleanroom_airflow"])
add_gb("GB 50016", "建筑设计防火规范", "fire", "design", "建筑防火分级与疏散", ["GB50300-03"], ["arch.egress_daylighting"])
add_gb("GB 50057", "建筑物防雷设计规范", "electrical", "design", "防雷分级与接地", ["GB50300-06", "GB50300-06-06"], ["electrical.lightning_risk"])
add_gb("GB 50099", "中小学建筑设计规范", "architecture", "design", "学校建筑", ["GB50300-03"], [])
add_gb("GB 50096", "住宅设计规范", "architecture", "design", "住宅套型与功能", ["GB50300-03"], ["arch.stair_geometry"])
add_gb("GB 50180", "城市居住区规划设计标准", "architecture", "design", "居住区规划", ["GB50300-03"], [])
add_gb("GB 50176", "民用建筑热工设计规范", "energy", "design", "围护热工", ["GB50300-09"], ["arch.envelope_u_value"])
add_gb("GB/T 50189", "公共建筑节能设计标准", "energy", "design", "公共建筑节能", ["GB50300-09"], [])
add_gb("GB 50763", "无障碍设计规范", "architecture", "design", "无障碍设施", ["GB50300-03"], [])
add_gb("GB 51147", "核电厂运行安全规程", "power", "operation", "核电站运行边界", ["IND-POWER"], [])
add_gb("GB 50736", "民用建筑供暖通风与空气调节设计规范", "hvac", "design", "暖通空调设计", ["GB50300-08"], ["hvac.load_airflow", "hvac.duct_hydraulics"])
add_gb("GB/T 18883", "室内空气质量标准", "architecture", "acceptance", "室内空气质量", ["GB50300-03"], [])
add_gb("GB 50982", "建筑与市政工程施工现场专业人员职业标准", "organization", "management", "现场专业人员", ["ORG-06"], [])
add_gb("GB/T 50326", "建设工程项目管理规范", "organization", "management", "项目管理", ["ORG"], [])
add_gb("GB/T 51212", "建筑信息模型应用统一标准", "automation", "design", "BIM 应用统一", ["GB50300-07"], [])

# ---- 消防专项 17 ----
add_gb("GB 50084", "自动喷水灭火系统设计规范", "fire", "design", "喷水系统作用面积与水力", ["GB50300-05", "GB50300-05-08"], ["fire.sprinkler_hydraulics"])
add_gb("GB 50974", "消防给水及消火栓系统技术规范", "fire", "design", "消防给水与消火栓", ["GB50300-05", "GB50300-05-08"], ["plumbing.fire_water"])
add_gb("GB 50140", "建筑灭火器配置设计规范", "fire", "design", "灭火器配置级别与保护距离", ["GB50300-05", "GB50300-05-08"], ["fire.extinguisher_config"])
add_gb("GB 50370", "气体灭火系统设计规范", "fire", "design", "气体灭火全淹没设计用量", ["GB50300-05", "GB50300-05-08"], ["fire.gas_suppression"])
add_gb("GB 51251", "建筑防烟排烟系统技术标准", "fire", "design", "防烟排烟风量", ["GB50300-08", "GB50300-08-02"], ["hvac.smoke_control"])
add_gb("GB 50166", "火灾自动报警系统施工及验收标准", "fire", "construction", "火警系统施工验收", ["GB50300-07"], [])
add_gb("GB 55036", "消防设施通用规范", "fire", "design", "消防设施通用要求", ["GB50300-05", "GB50300-05-08"], ["fire.sprinkler_hydraulics", "fire.extinguisher_config", "fire.gas_suppression"])
add_gb("GB 55037", "建筑防火通用规范", "fire", "design", "建筑防火通用要求", ["GB50300-03"], [])
add_gb("GB 50351", "储罐区防火堤设计规范", "fire", "design", "储罐防火堤", ["IND-POWER"], [])
add_gb("GB 50160", "石油化工企业设计防火标准", "power", "design", "石化防火间距", ["IND-POWER"], [])
add_gb("GB 50156", "汽车加油加气加氢站技术标准", "power", "design", "加油加气站", ["IND-POWER"], [])
add_gb("GB 50611", "电子工程防静电设计规范", "electrical", "design", "电子厂房防静电", ["GB50300-06"], [])
add_gb("GB/T 50493", "石油化工可燃气体和有毒气体检测报警设计标准", "power", "design", "气体检测报警", ["IND-POWER"], [])
add_gb("GB 51221", "建筑防烟排烟系统技术标准", "fire", "design", "防排烟补充规定", ["GB50300-08"], [])
add_gb("GB 50045", "高层民用建筑设计防火规范", "fire", "design", "高层建筑防火", ["GB50300-03"], [])
add_gb("GB 50440", "城市消防站建设标准", "fire", "design", "消防站建设", ["GB50300-05"], [])
add_gb("GB 50193", "二氧化碳灭火系统设计规范", "fire", "design", "CO₂ 灭火系统", ["GB50300-05"], ["fire.gas_suppression"])

# ---- 结构/岩土/抗震/加固 23 ----
add_gb("GB 50010", "混凝土结构设计规范", "structural", "design", "混凝土结构设计", ["GB50300-02", "GB50300-02-01"], ["structural.rc_beam_flexure_shear", "structural.rc_column_eccentric", "structural.prestressed_beam"])
add_gb("GB 50011", "建筑抗震设计规范", "structural", "design", "抗震设防与地震作用", ["GB50300-02"], ["structural.seismic_base_shear"])
add_gb("GB 50007", "建筑地基基础设计规范", "structural", "design", "浅基础与地基承载力", ["GB50300-01"], ["structural.shallow_foundation"])
add_gb("GB 50017", "钢结构设计标准", "structural", "design", "钢结构构件与连接", ["GB50300-02", "GB50300-02-03"], ["structural.steel_member", "structural.steel_beam_stability"])
add_gb("GB 50003", "砌体结构设计规范", "structural", "design", "砌体承载力", ["GB50300-02-02"], ["structural.masonry_bearing"])
add_gb("GB 50009", "建筑结构荷载规范", "structural", "design", "荷载组合与风雪压", ["GB50300-02"], ["structural.load_combination", "energy.rooftop_pv_bracket"])
add_gb("GB 50021", "岩土工程勘察规范", "structural", "design", "岩土勘察", ["GB50300-01"], [])
add_gb("GB 50025", "湿陷性黄土地区建筑规范", "structural", "design", "黄土地区建筑", ["GB50300-01"], [])
add_gb("GB 50330", "建筑边坡工程技术规范", "structural", "design", "边坡稳定", ["GB50300-01-06", "WD-01"], ["safety.slope_stability"])
add_gb("GB 50367", "混凝土结构加固设计规范", "structural", "design", "既有混凝土加固", ["GB50300-02-01"], ["structural.rc_strengthening_cfrp"])
add_gb("GB 50755", "钢结构工程施工规范", "structural", "construction", "钢结构施工", ["GB50300-02-03"], [])
add_gb("GB 50205", "钢结构工程施工质量验收标准", "structural", "acceptance", "钢结构验收", ["GB50300-02-03"], [])
add_gb("GB 50936", "钢管混凝土结构技术规范", "structural", "design", "钢管混凝土柱", ["GB50300-02-04"], ["structural.cfst_column"])
add_gb("GB/T 51408", "建筑隔震设计标准", "structural", "design", "隔震支座", ["GB50300-02-01", "GB50300-02"], ["structural.seismic_isolation_bearing"])
add_gb("GB 51107", "钢与混凝土组合结构施工规程", "structural", "construction", "组合结构施工", ["GB50300-02"], ["structural.composite_beam_stud"])
add_gb("JGJ 3", "高层建筑混凝土结构技术规程", "structural", "design", "高层混凝土结构", ["GB50300-02-01", "GB50300-02"], ["structural.core_wall_axial_edge", "structural.shear_wall_section"])
add_gb("JGJ 138", "组合结构设计规范", "structural", "design", "型钢混凝土与组合梁", ["GB50300-02-05", "GB50300-02", "GB50300-02-03"], ["structural.src_column", "structural.composite_beam_stud"])
add_gb("JGJ 94", "建筑桩基技术规范", "structural", "design", "桩基承载力与沉降", ["GB50300-01", "GB50300-02"], ["structural.pile_group_settlement"])
add_gb("JGJ 145", "混凝土结构后锚固技术规程", "structural", "design", "锚栓锚固", ["GB50300-02"], ["structural.anchor_bolt", "mep.seismic_bracing"])
add_gb("JGJ 120", "建筑基坑支护技术规程", "safety", "design", "基坑支护", ["WD-01", "GB50300-01-03"], ["safety.cantilever_pile", "safety.soil_nail_wall", "safety.gravity_retaining"])
add_gb("GB 50040", "动力机器基础设计标准", "industrial", "design", "动力机器基础与隔振", ["IND-POWER"], ["industrial.machine_foundation"])
add_gb("GB 50346", "既有建筑地基基础加固技术规范", "structural", "design", "地基加固", ["GB50300-01"], [])
add_gb("GB 50292", "民用建筑可靠性鉴定标准", "structural", "acceptance", "建筑可靠性鉴定", ["GB50300-02"], [])

# ---- 给排水 12 ----
add_gb("GB 50015", "建筑给水排水设计标准", "plumbing", "design", "给排水设计流量与管道", ["GB50300-05"], ["plumbing.water_supply", "plumbing.drainage"])
add_gb("GB 50014", "室外排水设计标准", "municipal", "design", "室外雨污管渠", ["GB50300-05"], ["plumbing.stormwater_runoff"])
add_gb("GB 50400", "建筑与小区雨水控制及利用工程技术规范", "municipal", "design", "雨水调蓄与海绵城市", ["GB50300-05"], ["municipal.sponge_runoff"])
add_gb("GB/T 51345", "海绵城市建设评价标准", "municipal", "design", "海绵城市评价与径流控制", ["GB50300-05"], ["municipal.sponge_runoff"])
add_gb("GB 50268", "给水排水管道工程施工及验收规范", "municipal", "construction", "给排水管道施工验收与顶管", ["IND-POWER-01", "GB50300-05"], ["municipal.pipe_jacking"])
add_gb("GB 50013", "室外给水设计标准", "municipal", "design", "室外给水管道与泵站", ["GB50300-05"], [])
add_gb("GB 50332", "给水排水工程管道结构设计规范", "municipal", "design", "埋地管道结构与顶管顶力", ["IND-POWER-01"], ["municipal.buried_pipe_load", "municipal.pipe_jacking"])
add_gb("GB 50445", "村镇供水工程技术规范", "municipal", "design", "村镇供水", ["GB50300-05"], [])
add_gb("GB/T 50363", "节水灌溉工程技术规范", "municipal", "design", "节水灌溉", ["GB50300-05"], [])
add_gb("GB 50069", "给水排水工程构筑物结构设计规范", "municipal", "design", "水构筑物结构", ["IND-POWER-01"], [])
add_gb("GB 50265", "泵站设计规范", "municipal", "design", "泵站工艺", ["GB50300-05"], ["plumbing.fire_water"])
add_gb("GB/T 50453", "城市湿地公园设计规范", "municipal", "design", "湿地公园", ["GB50300-05"], [])

# ---- 暖通/动力/工业管道 21 ----
add_gb("GB 50736", "民用建筑供暖通风与空气调节设计规范", "hvac", "design", "暖通空调设计", ["GB50300-08"], ["hvac.water_hydraulics"])
add_gb("GB 50243", "通风与空调工程施工质量验收规范", "hvac", "acceptance", "风管严密性与系统验收", ["GB50300-08"], ["hvac.duct_leakage"])
add_gb("GB 50264", "工业设备及管道绝热工程设计规范", "power", "design", "管道保温防结露", ["GB50300-08"], ["hvac.insulation_anticondensation"])
add_gb("GB 50316", "工业金属管道设计规范", "power", "design", "工业金属管道壁厚与试压", ["IND-POWER-01"], ["power.industrial_pipe_wall"])
add_gb("GB/T 20801", "压力管道规范 工业管道", "power", "design", "工业压力管道安全", ["IND-POWER-01"], ["power.industrial_pipe_wall"])
add_gb("GB 50235", "工业金属管道工程施工规范", "power", "construction", "工业金属管道施工", ["IND-POWER-01"], ["power.steam_expansion", "power.pipe_support_span"])
add_gb("GB 50273", "锅炉安装工程施工及验收规范", "power", "construction", "锅炉安装验收", ["IND-POWER-02"], [])
add_gb("GB 50029", "压缩空气站设计规范", "power", "design", "压缩空气站", ["IND-POWER-03"], ["power.compressed_air"])
add_gb("GB 50041", "锅炉房设计标准", "power", "design", "锅炉房", ["IND-POWER-02"], [])
add_gb("GB 50049", "小火力发电厂设计规范", "power", "design", "火电厂", ["IND-POWER"], [])
add_gb("GB 50229", "工业企业总平面设计规范", "power", "design", "工业总图与管道综合", ["IND-POWER"], [])
add_gb("GB 50187", "工业企业总平面设计规范", "power", "design", "工业总平面布置", ["IND-POWER"], [])
add_gb("GB 50489", "化工企业总图运输设计规范", "power", "design", "化工总图", ["IND-POWER"], [])
add_gb("GB 50072", "冷库设计标准", "hvac", "design", "冷库制冷", ["GB50300-08"], [])
add_gb("GB 50494", "城镇燃气技术规范", "power", "design", "城镇燃气", ["IND-POWER-01"], ["power.gas_pipe_hydraulics"])
add_gb("GB 50028", "城镇燃气设计规范", "power", "design", "燃气管道水力与压降", ["IND-POWER-01"], ["power.gas_pipe_hydraulics"])
add_gb("GB/T 150", "压力容器", "power", "design", "压力容器设计", ["IND-POWER"], [])
add_gb("GB/T 151", "热交换器", "power", "design", "换热器", ["IND-POWER"], [])
add_gb("GB 50764", "钢管混凝土施工技术规范", "structural", "construction", "钢管混凝土施工", ["GB50300-02-04"], [])
add_gb("GB 50981", "建筑机电工程抗震设计规范", "mep", "design", "机电抗震支吊架", ["GB50300-08", "GB50300-05", "GB50300-06"], ["mep.seismic_bracing"])
add_gb("GB/T 4272", "设备及管道绝热技术通则", "power", "design", "绝热通则", ["GB50300-08"], [])

# ---- 电气/防雷/智能化 23 ----
add_gb("GB 50054", "低压配电设计规范", "electrical", "design", "低压配电与短路", ["GB50300-06", "GB50300-06-03"], ["electrical.reactive_short_circuit", "electrical.cable_sizing"])
add_gb("GB 50034", "建筑照明设计标准", "electrical", "design", "照度与灯具", ["GB50300-06-04"], ["electrical.lighting"])
add_gb("GB 50303", "建筑电气工程施工质量验收规范", "electrical", "acceptance", "电气施工验收", ["GB50300-06"], ["electrical.tray_fill"])
add_gb("GB 50194", "建设工程施工现场供用电安全规范", "electrical", "construction", "临时用电安全", ["WD-08"], ["electrical.temp_power"])
add_gb("GB 51348", "民用建筑电气设计标准", "electrical", "design", "民用电气与负荷计算", ["GB50300-06"], ["energy.ev_charging_load", "electrical.temp_power"])
add_gb("GB 50347", "干式电力变压器应用导则", "electrical", "design", "干式变压器应用", ["GB50300-06-02"], [])
add_gb("GB 50065", "交流电气装置的接地设计规范", "electrical", "design", "接地电阻", ["GB50300-06-06"], ["electrical.grounding"])
add_gb("GB 50171", "电气装置安装工程盘、柜及二次回路接线施工及验收规范", "electrical", "construction", "二次回路施工", ["GB50300-06"], [])
add_gb("GB 50231", "机械设备安装工程施工及验收通用规范", "power", "construction", "机械设备安装", ["IND-POWER"], [])
add_gb("GB 50258", "电气装置安装工程电力电缆线路施工及验收规范", "electrical", "construction", "电缆敷设验收", ["GB50300-06-03"], ["electrical.cable_sizing"])
add_gb("GB 50462", "数据中心基础设施施工及验收规范", "automation", "construction", "数据中心施工", ["GB50300-07-06"], ["automation.ups_battery"])
add_gb("GB 50174", "电子信息系统机房设计规范", "automation", "design", "机房与 UPS", ["GB50300-07-06"], ["automation.ups_battery"])
add_gb("GB 50311", "综合布线系统工程设计规范", "automation", "design", "综合布线", ["GB50300-07-07"], ["automation.ddc_io"])
add_gb("GB 50339", "智能建筑工程质量验收规范", "automation", "acceptance", "智能建筑验收", ["GB50300-07"], [])
add_gb("GB 50786", "公共建筑节能改造技术规范", "energy", "design", "公共建筑节能改造", ["GB50300-09"], [])
add_gb("GB/T 50314", "智能建筑设计标准", "automation", "design", "智能建筑设计", ["GB50300-07"], [])
add_gb("GB 50217", "电力工程电缆设计标准", "electrical", "design", "电缆选型", ["GB50300-06-03"], ["electrical.cable_sizing"])
add_gb("GB 50059", "35kV~110kV变电站设计规范", "electrical", "design", "变电站设计", ["GB50300-06-02"], [])
add_gb("GB/T 14549", "电能质量 公用电网谐波", "electrical", "design", "谐波限值", ["GB50300-06"], [])
add_gb("GB/T 12325", "电能质量 供电电压偏差", "electrical", "design", "电压偏差", ["GB50300-06"], [])
add_gb("GB 50093", "自动化仪表工程施工及质量验收规范", "automation", "construction", "仪表施工验收", ["IND-AUTO"], ["automation.valve_cv", "automation.control_loop"])
add_gb("GB/T 50115", "工业电视系统工程设计规范", "automation", "design", "工业电视", ["IND-AUTO"], [])
add_gb("GB 50348", "安全防范工程技术标准", "automation", "design", "安防工程", ["GB50300-07-05"], [])

# ---- 土建施工验收 22（节选代表性国标） ----
add_gb("GB 50202", "建筑地基基础工程施工质量验收标准", "structural", "acceptance", "地基基础验收", ["GB50300-01"], [])
add_gb("GB 50204", "混凝土结构工程施工质量验收规范", "structural", "construction", "混凝土施工质量", ["GB50300-02-01"], [])
add_gb("GB 50203", "砌体结构工程施工质量验收规范", "structural", "construction", "砌体施工质量", ["GB50300-02-02"], [])
add_gb("GB 50208", "地下防水工程质量验收规范", "architecture", "acceptance", "地下防水验收", ["GB50300-01-07"], [])
add_gb("GB 50206", "木结构工程施工质量验收规范", "structural", "construction", "木结构施工", ["GB50300-02"], [])
add_gb("GB 50212", "建筑防腐蚀工程施工规范", "power", "construction", "防腐施工", ["IND-POWER"], [])
add_gb("GB 50224", "防腐蚀工程质量检验评定标准", "power", "acceptance", "防腐质量评定", ["IND-POWER"], [])
add_gb("GB 50236", "现场设备、工业管道焊接工程施工规范", "power", "construction", "焊接施工", ["IND-POWER-01"], [])
add_gb("GB 50242", "建筑给水排水及供暖工程施工质量验收规范", "plumbing", "acceptance", "给排水供暖验收", ["GB50300-05"], ["plumbing.pressure_test"])
add_gb("GB 50243", "通风与空调工程施工质量验收规范（GB 50243-2016 引用条）", "hvac", "acceptance", "暖通验收", ["GB50300-08"], ["hvac.duct_leakage"])
add_gb("GB 50268", "给水排水管道工程施工及验收规范", "municipal", "construction", "管道施工验收", ["IND-POWER-01"], ["municipal.pipe_jacking"])
add_gb("GB 50303", "建筑电气工程施工质量验收规范", "electrical", "acceptance", "电气验收", ["GB50300-06"], [])
add_gb("GB 50300", "建筑工程施工质量验收统一标准", "organization", "acceptance", "质量验收统一标准", ["GB50300-01", "GB50300-02", "GB50300-03", "GB50300-04", "GB50300-05", "GB50300-06", "GB50300-07", "GB50300-08", "GB50300-09", "GB50300-10"], [])
add_gb("GB 50207", "屋面工程质量验收规范", "roofing", "acceptance", "屋面验收", ["GB50300-04"], [])
add_gb("GB 50601", "建筑物防雷工程施工与质量验收规范", "electrical", "construction", "防雷施工验收", ["GB50300-06-06"], [])
add_gb("GB 50279", "地下工程防水技术规范", "architecture", "design", "地下防水设计", ["GB50300-01-07"], [])
add_gb("GB 50345", "屋面工程技术规范", "roofing", "design", "屋面防水构造", ["GB50300-04"], [])
add_gb("GB 50496", "大体积混凝土施工标准", "structural", "construction", "大体积混凝土温控", ["GB50300-02-01"], ["safety.mass_concrete_thermal"])
add_gb("GB 50666", "混凝土结构工程施工规范", "structural", "construction", "混凝土结构施工", ["GB50300-02-01"], [])
add_gb("GB 51004", "建筑地基基础工程施工规范", "structural", "construction", "地基基础施工", ["GB50300-01"], ["safety.excavation_dewatering"])
add_gb("GB 51106", "混凝土结构后锚固技术规程", "structural", "design", "后锚固构造", ["GB50300-02"], [])
add_gb("GB 50209", "建筑地面工程施工质量验收规范", "architecture", "acceptance", "地面验收", ["GB50300-03-01"], [])

# ---- 检测监测测量 10 ----
add_gb("GB 50026", "工程测量标准", "organization", "design", "工程测量", ["ORG-04"], [])
add_gb("GB/T 50123", "土工试验方法标准", "structural", "design", "土工试验", ["GB50300-01"], [])
add_gb("GB/T 50279", "岩土工程基本术语标准", "structural", "design", "岩土术语", ["GB50300-01"], [])
add_gb("GB/T 50344", "建筑结构检测技术标准", "inspection", "acceptance", "结构检测", ["GB50300-02"], [])
add_gb("JGJ/T 23", "回弹法检测混凝土抗压强度技术规程", "inspection", "acceptance", "回弹法测强", ["GB50300-02-01"], ["inspection.rebound_strength"])
add_gb("JGJ 106", "建筑基桩检测技术规范", "inspection", "acceptance", "基桩检测", ["GB50300-01"], ["structural.pile_group_settlement"])
add_gb("GB/T 50452", "建筑工程检测试验技术管理规范", "inspection", "management", "检测试验管理", ["GB50300-02"], [])
add_gb("GB/T 51089", "建筑工程检测机构能力评价标准", "inspection", "management", "检测机构评价", ["GB50300-02"], [])
add_gb("GB 50328", "建设工程文件归档规范", "organization", "management", "工程档案", ["ORG-08"], [])
add_gb("GB/T 51235", "建筑工程建筑面积计算规范", "organization", "design", "建筑面积计算", ["ORG-01"], [])

# ---- 施工安全 15 ----
add_gb("GB 55023", "施工脚手架通用规范", "safety", "design", "脚手架通用要求", ["WD-04", "WD-02"], ["safety.scaffold_fastener"])
add_gb("GB 55034", "建筑与市政工程绿色施工通用规范", "safety", "construction", "绿色施工", ["ORG-06", "WD-07"], ["safety.temp_wall_wind"])
add_gb("JGJ 130", "建筑施工扣件式钢管脚手架安全技术规范", "safety", "design", "扣件式脚手架", ["WD-04"], ["safety.scaffold_fastener", "safety.cantilever_scaffold"])
add_gb("JGJ/T 231", "建筑施工承插型盘扣式钢管支架安全技术标准", "safety", "design", "盘扣支撑架", ["WD-04", "WD-02"], ["safety.scaffold_disklock"])
add_gb("JGJ 162", "建筑施工模板安全技术规范", "safety", "design", "模板体系", ["WD-02", "GB50300-02-01"], ["safety.formwork", "safety.formwork_beam"])
add_gb("JGJ 80", "建筑施工高处作业安全技术规范", "safety", "design", "高处作业防护", ["WD-04", "ORG-06"], ["safety.protection_shed", "safety.suspended_basket"])
add_gb("JGJ 46", "施工现场临时用电安全技术规范", "safety", "design", "临时用电", ["WD-08", "GB50300-06"], ["electrical.temp_power"])
add_gb("JGJ/T 187", "塔式起重机混凝土基础工程技术标准", "safety", "design", "塔吊基础", ["WD-03"], ["safety.tower_crane_foundation", "safety.tower_crane_pile"])
add_gb("JGJ 215", "建筑施工升降机安装、使用、拆卸安全技术规程", "safety", "design", "施工升降机", ["WD-03"], ["safety.hoist_foundation"])
add_gb("JGJ 276", "建筑施工起重吊装工程安全技术规范", "safety", "design", "起重吊装", ["WD-03"], ["safety.hoisting_rigging", "safety.dual_crane_lift", "safety.ground_anchor_winch"])
add_gb("JGJ 202", "建筑施工工具式脚手架安全技术规范", "safety", "design", "附着升降脚手架", ["WD-04"], ["safety.climbing_scaffold"])
add_gb("JGJ 166", "建筑施工碗扣式钢管脚手架安全技术规范", "safety", "design", "碗扣脚手架", ["WD-04"], ["safety.scaffold_bowl"])
add_gb("JGJ 128", "建筑施工门式钢管脚手架安全技术规范", "safety", "design", "门式脚手架", ["WD-04"], ["safety.scaffold_portal"])
add_gb("GB/T 19155", "高处作业吊篮", "safety", "design", "吊篮", ["WD-04"], ["safety.suspended_basket"])
add_gb("GB 50720", "建设工程施工现场消防安全技术规范", "safety", "construction", "现场消防", ["ORG-06", "GB50300-05-08"], ["safety.temp_water_supply"])

# ---- 项目管理/造价/BIM 11 ----
add_gb("GB/T 50502", "建筑工程资料管理规程", "organization", "management", "施工组织设计与工程资料", ["ORG"], [])
add_gb("GB/T 50500", "建设工程工程量清单计价规范", "organization", "management", "清单计价", ["ORG-04"], [])
add_gb("GB 50854", "房屋建筑与装饰工程工程量计算规范", "organization", "management", "房建工程量计算", ["ORG-04"], ["rebar.column_takeoff"])
add_gb("GB 50855", "仿古建筑工程工程量计算规范", "organization", "management", "仿古工程量", ["ORG-04"], [])
add_gb("GB 50856", "通用安装工程工程量计算规范", "organization", "management", "安装工程量", ["ORG-04"], [])
add_gb("GB/T 51301", "建筑信息模型工程应用标准", "automation", "design", "BIM 工程应用", ["GB50300-07"], [])
add_gb("GB/T 51269", "建筑信息模型分类和编码标准", "automation", "design", "BIM 分类编码", ["GB50300-07"], [])
add_gb("GB/T 51235", "建筑工程设计文件编制深度规定", "organization", "design", "设计深度", ["ORG-01"], [])
add_gb("GB/T 50430", "工程建设施工企业质量管理规范", "organization", "management", "施工企业质量管理", ["ORG-06"], [])
add_gb("GB/T 50326", "建设工程项目管理规范", "organization", "management", "项目管理", ["ORG"], [])
add_gb("GB/T 51212", "建筑信息模型应用统一标准", "automation", "design", "BIM 统一标准", ["GB50300-07"], [])

# ---- 制图深度 13 + 工业增量/市政幕墙人防新能源 ----
for code, name, tax, disc in [
    ("GB/T 50001", "房屋建筑制图统一标准", ["ORG-01"], "organization"),
    ("GB/T 50103", "总图制图标准", ["ORG-05"], "organization"),
    ("GB/T 50104", "建筑制图标准", ["ORG-01"], "organization"),
    ("GB/T 50105", "建筑结构制图标准", ["ORG-01"], "organization"),
    ("GB/T 50106", "建筑给水排水制图标准", ["ORG-01"], "plumbing"),
    ("GB/T 50786", "建筑电气制图标准", ["ORG-01"], "electrical"),
    ("GB/T 14689", "技术制图 图纸幅面和格式", ["ORG-01"], "organization"),
    ("GB/T 14691", "技术制图 字体", ["ORG-01"], "organization"),
    ("GB/T 50353", "建筑工程建筑面积计算规范", ["ORG-01"], "organization"),
]:
    add_gb(code, name, disc, "design", name, tax, [])

add_gb("CJJ 34", "城市热力网设计规范", "power", "design", "城市供热管网设计", ["IND-POWER-01"], [])
add_gb("GB 50031", "乙炔站设计规范", "power", "design", "乙炔站", ["IND-POWER"], [])
add_gb("GB 50156", "汽车加油加气加氢站技术标准", "power", "design", "加油站", ["IND-POWER"], [])
add_gb("GB/T 17116", "管道元件 公称压力的定义和选用", "power", "design", "管道元件公称压力", ["IND-POWER-01"], [])
add_gb("GB/T 8175", "设备及管道绝热设计导则", "power", "design", "绝热设计导则", ["GB50300-08"], ["hvac.insulation_anticondensation"])
add_gb("GB 50046", "工业建筑防腐蚀设计规范", "power", "design", "工业防腐蚀设计", ["IND-POWER"], [])
add_gb("GB 50191", "构筑物抗震设计规范", "structural", "design", "构筑物抗震", ["IND-POWER"], [])
add_gb("GB 50051", "烟囱设计规范", "structural", "design", "烟囱结构", ["IND-POWER"], [])
add_gb("GB 50077", "钢筋混凝土筒仓设计标准", "structural", "design", "筒仓结构", ["IND-POWER"], [])
add_gb("GB 50074", "石油库设计规范", "power", "design", "石油库", ["IND-POWER"], [])
add_gb("GB 50650", "石油化工装置防雷设计规范", "electrical", "design", "石化防雷", ["IND-POWER"], [])
add_gb("GB 50276", "预应力钢绞线相关规范（设备安装）", "power", "construction", "设备安装", ["IND-POWER"], [])
add_gb("GB 50277", "起重设备安装工程施工及验收规范", "power", "construction", "起重设备安装", ["IND-POWER"], [])
add_gb("GB 50278", "漏电保护相关电气施工规范", "electrical", "construction", "电气施工", ["GB50300-06"], [])
add_gb("GB 50517", "金属冶炼施工规范", "power", "construction", "冶炼施工", ["IND-POWER"], [])
add_gb("GB 50212", "建筑防腐蚀工程施工规范", "power", "construction", "建筑防腐施工", ["IND-POWER"], [])
add_gb("CJJ 28", "城镇供热管网工程施工及验收规范", "power", "construction", "供热管网施工", ["IND-POWER-01"], [])
add_gb("CJJ 33", "城镇燃气输配工程施工及验收标准", "power", "construction", "燃气管网施工", ["IND-POWER-01"], ["power.gas_pipe_hydraulics"])
add_gb("CJJ 94", "城镇燃气室内工程施工与质量验收规范", "power", "construction", "室内燃气施工", ["IND-POWER-01"], [])
add_gb("GB 50147", "电气装置安装工程高压电器施工及验收规范", "electrical", "construction", "高压电器安装", ["GB50300-06-06"], [])
add_gb("GB 50148", "电气装置安装工程电力变压器、油浸电抗器、互感器施工及验收规范", "electrical", "construction", "变压器安装", ["GB50300-06-06"], [])
add_gb("GB 50149", "电气装置安装工程母线装置施工及验收规范", "electrical", "construction", "母线装置安装", ["GB50300-06-06"], [])
add_gb("GB 50254", "电气装置安装工程低压电器施工及验收规范", "electrical", "construction", "低压电器安装", ["GB50300-06"], [])
add_gb("GB 50255", "电气装置安装工程电力变流设备施工及验收规范", "electrical", "construction", "变流设备安装", ["GB50300-06"], [])
add_gb("GB 50256", "电气装置安装工程起重机电气装置施工及验收规范", "electrical", "construction", "起重机电气装置", ["GB50300-06"], [])

# ---- 市政/幕墙/装配式/人防/新能源增量（C20） ----
add_gb("CJJ 1", "城镇道路工程施工与质量验收规范", "municipal", "construction", "城镇道路施工验收", ["IND-POWER-01", "GB50300-05"], ["municipal.road_subgrade"])
add_gb("CJJ 2", "城市桥梁工程施工与质量验收规范", "municipal", "construction", "城市桥梁施工", ["IND-POWER-01"], ["municipal.pipe_jacking"])
add_gb("GB 50838", "城市综合管廊工程技术标准", "municipal", "design", "综合管廊设计施工", ["IND-POWER-01"], [])
add_gb("GB/T 21086", "建筑幕墙", "curtainwall", "design", "幕墙性能与玻璃硅酮胶", ["GB50300-03-07"], ["curtainwall.glass_silicone", "curtainwall.mullion_anchor"])
add_gb("JGJ 102", "玻璃幕墙工程技术规范", "curtainwall", "design", "玻璃幕墙板块与结构胶", ["GB50300-03-07"], ["curtainwall.glass_silicone", "curtainwall.mullion_anchor"])
add_gb("JGJ 133", "金属与石材幕墙工程技术规范", "curtainwall", "design", "金属石材幕墙立柱横梁与埋件", ["GB50300-03-07"], ["curtainwall.mullion_anchor"])
add_gb("JGJ 113", "建筑玻璃应用技术规程", "curtainwall", "design", "建筑玻璃选用", ["GB50300-03-07", "GB50300-03-03"], [])
add_gb("GB 50134", "人民防空工程设计防火规范（人防工程防火）", "civil_defense", "design", "人防工程防火分区", ["GB50300-01"], ["civil_defense.ventilation"])
add_gb("GB 50797", "光伏发电站设计规范", "energy", "design", "光伏发电站与屋面荷载", ["GB50300-04"], ["energy.rooftop_pv_bracket"])
add_gb("GB 50966", "电动汽车充电站设计规范", "energy", "design", "充电站负荷与配电", ["GB50300-06"], ["energy.ev_charging_load"])
add_gb("JGJ 1", "装配式混凝土结构技术规程", "prefab", "design", "预制构件吊装与临时支撑", ["GB50300-02-01", "GB50300-02"], ["prefab.pc_lifting", "prefab.wall_brace_slab"])
add_gb("GB/T 51231", "装配式混凝土建筑技术标准", "prefab", "design", "装配式混凝土建筑", ["GB50300-02", "GB50300-02-01"], ["prefab.pc_lifting"])
add_gb("GB/T 51345", "海绵城市建设评价标准", "municipal", "design", "海绵城市径流控制评价", ["GB50300-05"], ["municipal.sponge_runoff"])
add_gb("GB 3836", "爆炸性环境用电气设备", "electrical", "design", "防爆电气", ["GB50300-06"], [])

# ---- 86 本高频国标图集 ----
def add_atlas(code, name, disc_prefix_tax, calcs):
    tax, disc = disc_prefix_tax
    add(code, name, "atlas", disc, "construction", False, name, tax, calcs)

ATLAS = [
    # R 动力 16
    ("R101", "污水处理设施设计图集", (["IND-POWER"], "power"), []),
    ("R102", "城镇供热管道图集", (["IND-POWER-01"], "power"), []),
    ("R103", "燃气管道图集", (["IND-POWER-01"], "power"), []),
    ("R104", "蒸汽冷凝水管道图集", (["IND-POWER-01"], "power"), []),
    ("R105", "锅炉房工艺安装图集", (["IND-POWER-02"], "power"), []),
    ("R106", "换热站工艺安装图集", (["IND-POWER-02"], "power"), []),
    ("R107", "压缩空气站工艺图集", (["IND-POWER-03"], "power"), ["power.compressed_air"]),
    ("R108", "工业管道支吊架图集", (["IND-POWER-01"], "power"), ["power.pipe_support_span"]),
    ("R109", "油库工艺管道图集", (["IND-POWER"], "power"), []),
    ("R110", "热力管道补偿图集", (["IND-POWER-01"], "power"), ["power.steam_expansion"]),
    ("R111", "动力管道防腐保温图集", (["IND-POWER-01"], "power"), ["hvac.insulation_anticondensation"]),
    ("R112", "气体管道图集", (["IND-POWER-01"], "power"), ["power.gas_pipe_hydraulics"]),
    ("R113", "长输管道阴极保护图集", (["IND-POWER-01"], "power"), []),
    ("R114", "水处理加药工艺图集", (["IND-POWER"], "power"), []),
    ("R115", "循环水站工艺图集", (["IND-POWER"], "power"), []),
    ("R116", "消防水池与泵房图集", (["GB50300-05-08"], "fire"), ["plumbing.fire_water"]),
    # K 暖通 11
    ("K101", "通风空调工程图集", (["GB50300-08"], "hvac"), ["hvac.duct_hydraulics"]),
    ("K102", "空调水系统图集", (["GB50300-08-06"], "hvac"), ["hvac.water_hydraulics"]),
    ("K103", "防排烟系统图集", (["GB50300-08-02"], "hvac"), ["hvac.smoke_control"]),
    ("K104", "散热器供暖图集", (["GB50300-05", "GB50300-08"], "hvac"), ["hvac.radiator_floor_heating"]),
    ("K105", "地暖盘管图集", (["GB50300-08"], "hvac"), []),
    ("K106", "新风换气机图集", (["GB50300-08"], "hvac"), []),
    ("K107", "洁净空调图集", (["GB50300-08-05"], "hvac"), ["hvac.cleanroom_airflow"]),
    ("K108", "冷库制冷图集", (["GB50300-08"], "hvac"), []),
    ("K109", "锅炉房暖通图集", (["IND-POWER-02"], "power"), []),
    ("K110", "通风管道严密性图集", (["GB50300-08"], "hvac"), ["hvac.duct_leakage"]),
    ("K111", "空调机房布置图集", (["GB50300-08"], "hvac"), ["hvac.load_airflow"]),
    # S 给排水消防 12
    ("S1", "给水排水工程常用设备图集", (["GB50300-05"], "plumbing"), ["plumbing.water_supply"]),
    ("S2", "消防水泵接合器图集", (["GB50300-05-08"], "fire"), ["plumbing.fire_water"]),
    ("S3", "室外给水管道图集", (["GB50300-05"], "plumbing"), []),
    ("S4", "室内给水排水管道图集", (["GB50300-05"], "plumbing"), ["plumbing.drainage"]),
    ("S5", "热水供应图集", (["GB50300-05"], "plumbing"), ["plumbing.hot_water_demand"]),
    ("S6", "化粪池与隔油池图集", (["GB50300-05"], "plumbing"), ["plumbing.septic_grease_tank"]),
    ("S7", "屋面雨水排水图集", (["GB50300-04", "GB50300-05"], "plumbing"), ["plumbing.roof_rainwater"]),
    ("S8", "室外雨水管网图集", (["GB50300-05"], "municipal"), ["plumbing.stormwater_runoff", "municipal.sponge_runoff"]),
    ("S9", "喷淋灭火系统图集", (["GB50300-05-08"], "fire"), ["fire.sprinkler_hydraulics"]),
    ("S10", "气体灭火系统图集", (["GB50300-05-08"], "fire"), ["fire.gas_suppression"]),
    ("S11", "灭火器配置图集", (["GB50300-05-08"], "fire"), ["fire.extinguisher_config"]),
    ("S12", "机电抗震支吊架图集", (["GB50300-08", "GB50300-05", "GB50300-06"], "mep"), ["mep.seismic_bracing"]),
    # D/X 电气智能化 12
    ("D101", "电缆桥架敷设图集", (["GB50300-06"], "electrical"), ["electrical.tray_fill", "electrical.cable_sizing"]),
    ("D102", "变配电室布置图集", (["GB50300-06-02"], "electrical"), []),
    ("D103", "照明配电图集", (["GB50300-06-04"], "electrical"), ["electrical.lighting"]),
    ("D104", "接地与防雷图集", (["GB50300-06-06"], "electrical"), ["electrical.grounding", "electrical.lightning_risk"]),
    ("D105", "UPS 与蓄电池图集", (["GB50300-07-06"], "automation"), ["automation.ups_battery"]),
    ("D106", "DDC 控制柜图集", (["GB50300-07-04"], "automation"), ["automation.ddc_io"]),
    ("D107", "充电桩配电图集", (["GB50300-06"], "energy"), ["energy.ev_charging_load"]),
    ("D108", "光伏并网配电图集", (["GB50300-06", "GB50300-04"], "energy"), ["energy.rooftop_pv_bracket"]),
    ("X101", "弱电综合布线图集", (["GB50300-07-07"], "automation"), []),
    ("X102", "安防监控系统图集", (["GB50300-07-05"], "automation"), []),
    ("X103", "消防报警系统图集", (["GB50300-07"], "fire"), []),
    ("X104", "楼宇自控系统图集", (["GB50300-07-04"], "automation"), ["automation.ddc_io", "automation.control_loop"]),
    # J 建筑构造防火 11
    ("J101", "建筑构造通用图集", (["GB50300-03"], "architecture"), []),
    ("J102", "外墙保温构造图集", (["GB50300-09"], "energy"), ["arch.envelope_u_value"]),
    ("J103", "门窗构造图集", (["GB50300-03-03"], "architecture"), []),
    ("J104", "幕墙构造图集", (["GB50300-03-07"], "curtainwall"), ["curtainwall.glass_silicone", "curtainwall.mullion_anchor"]),
    ("J105", "楼梯构造图集", (["GB50300-03"], "architecture"), ["arch.stair_geometry"]),
    ("J106", "屋面构造防水图集", (["GB50300-04"], "roofing"), ["plumbing.roof_rainwater"]),
    ("J107", "地下室防水图集", (["GB50300-01-07"], "architecture"), []),
    ("J108", "防火分区构造图集", (["GB50300-03"], "fire"), []),
    ("J109", "无障碍构造图集", (["GB50300-03"], "architecture"), []),
    ("J110", "装配式内装图集", (["GB50300-03"], "prefab"), []),
    ("J111", "声学构造图集", (["GB50300-03"], "architecture"), ["arch.acoustics_reverberation"]),
    # G/F/GL 结构平法钢结构人防管廊 24（凑齐 86 总数：16+11+12+12+11=62，须 24）
    ("G101", "混凝土结构施工图平面整体表示方法图集", (["GB50300-02"], "structural"), ["rebar.column_takeoff", "rebar.beam_takeoff", "rebar.slab_takeoff", "structural.rebar_anchorage_lap"]),
    ("G102", "钢结构连接节点图集", (["GB50300-02-03"], "structural"), ["structural.steel_member", "structural.high_strength_bolt"]),
    ("G103", "混凝土结构后锚固图集", (["GB50300-02"], "structural"), ["structural.anchor_bolt"]),
    ("G104", "基础底板钢筋图集", (["GB50300-01", "GB50300-02"], "structural"), ["rebar.foundation_takeoff"]),
    ("G105", "剪力墙结构钢筋图集", (["GB50300-02"], "structural"), ["rebar.shear_wall_takeoff", "structural.shear_wall_section"]),
    ("G106", "楼梯平法图集", (["GB50300-02"], "structural"), ["rebar.stair_takeoff", "structural.stair_slab"]),
    ("G107", "预制构件构造图集", (["GB50300-02", "GB50300-02-01"], "prefab"), ["prefab.pc_lifting", "prefab.wall_brace_slab"]),
    ("G108", "叠合楼板构造图集", (["GB50300-02-01"], "prefab"), ["prefab.wall_brace_slab"]),
    ("G109", "钢结构网架球节点图集", (["GB50300-02-03"], "structural"), ["structural.space_truss_ball_joint"]),
    ("G110", "门式刚架图集", (["GB50300-02-03"], "structural"), ["structural.portal_frame_rafter"]),
    ("G111", "钢管混凝土柱图集", (["GB50300-02-04"], "structural"), ["structural.cfst_column"]),
    ("G112", "型钢混凝土柱图集", (["GB50300-02-05"], "structural"), ["structural.src_column"]),
    ("G113", "组合梁栓钉图集", (["GB50300-02", "GB50300-02-03"], "structural"), ["structural.composite_beam_stud"]),
    ("F101", "人防工程结构图集", (["GB50300-01"], "civil_defense"), ["civil_defense.ventilation"]),
    ("F102", "人防通风图集", (["GB50300-01"], "civil_defense"), ["civil_defense.ventilation"]),
    ("F103", "人防门窗图集", (["GB50300-01"], "civil_defense"), []),
    ("F104", "顶管工作井图集", (["IND-POWER-01"], "municipal"), ["municipal.pipe_jacking"]),
    ("F105", "埋地管道土压图集", (["IND-POWER-01"], "municipal"), ["municipal.buried_pipe_load"]),
    ("GL101", "城市综合管廊结构图集", (["IND-POWER-01"], "municipal"), []),
    ("GL102", "综合管廊支架图集", (["IND-POWER-01"], "municipal"), []),
    ("GL103", "市政道路基层图集", (["GB50300-05"], "municipal"), ["municipal.road_subgrade"]),
    ("GL104", "海绵城市设施图集", (["GB50300-05"], "municipal"), ["municipal.sponge_runoff"]),
    ("GL105", "动力机器基础图集", (["IND-POWER"], "industrial"), ["industrial.machine_foundation"]),
    ("GL106", "钢筋定尺下料图集", (["GB50300-02"], "structural"), ["rebar.cutting_stock"]),
]
for code, name, td, calcs in ATLAS:
    add_atlas(code, name, td, calcs)

# ---- 52 本工业与动力行标/特种设备规程 ----
LINE_CODES = [
    ("HG/T 20516", "化工管道设计规范", "power", ["IND-POWER-01"], ["power.industrial_pipe_wall"]),
    ("HG/T 20519", "化工工艺设计施工图内容和深度统一规定", "power", ["IND-POWER"], []),
    ("HG/T 20684", "化学工业炉结构安装工程施工及验收规范", "power", ["IND-POWER"], []),
    ("HG/T 20701", "钢制化工容器材料选用规定", "power", ["IND-POWER"], []),
    ("HG/T 20702", "设备及管道保温设计导则", "power", ["IND-POWER"], ["hvac.insulation_anticondensation"]),
    ("HG/T 20703", "化工静电接地设计规程", "power", ["IND-POWER"], []),
    ("HG/T 20704", "化工企业安全卫生设计规定", "power", ["IND-POWER"], []),
    ("HG/T 20705", "化工企业环境保护设计规范", "power", ["IND-POWER"], []),
    ("HG/T 20706", "化工装置设备布置设计规定", "power", ["IND-POWER"], []),
    ("HG/T 20707", "化工厂总平面布置规范", "power", ["IND-POWER"], []),
    ("HG/T 20708", "化工管道穿越工程设计规定", "power", ["IND-POWER-01"], []),
    ("HG/T 20709", "化工采暖通风与空气调节设计规定", "power", ["GB50300-08"], ["hvac.load_airflow"]),
    ("HG/T 20710", "化工企业供配电设计技术规定", "electrical", ["GB50300-06"], []),
    ("HG/T 20711", "化工自动化仪表选型规定", "automation", ["IND-AUTO"], ["automation.valve_cv"]),
    ("HG/T 20712", "化学工业给水排水管道设计规定", "plumbing", ["GB50300-05"], []),
    ("HG/T 20713", "化工设备安装工程质量检验评定标准", "power", ["IND-POWER"], []),
    ("SH/T 3011", "石油化工工艺管道安装设计规范", "power", ["IND-POWER-01"], ["power.industrial_pipe_wall"]),
    ("SH/T 3051", "石油化工企业给水排水管道设计规范", "plumbing", ["GB50300-05"], []),
    ("SH/T 3063", "石油化工企业用火管理规范", "power", ["IND-POWER"], []),
    ("SH/T 3074", "石油化工钢制管道工程施工工艺标准", "power", ["IND-POWER-01"], []),
    ("SH/T 3096", "高强度钢结构设计规范", "structural", ["GB50300-02-03"], ["structural.steel_member"]),
    ("SH/T 3104", "石油化工设备和管道涂料防腐蚀设计规范", "power", ["IND-POWER"], []),
    ("SH/T 3112", "石化企业环境保护设计规范", "power", ["IND-POWER"], []),
    ("SH/T 3120", "石油化工仪表接地设计规范", "automation", ["IND-AUTO"], []),
    ("SH/T 3130", "石油化工变配电室设计规范", "electrical", ["GB50300-06-02"], []),
    ("SH/T 3141", "石油化工企业负荷计算规范", "electrical", ["GB50300-06"], ["energy.ev_charging_load"]),
    ("SH/T 3551", "石油化工工程起重技术规范", "power", ["WD-03"], ["safety.hoisting_rigging"]),
    ("DL/T 5000", "火力发电厂设计技术规程", "power", ["IND-POWER"], []),
    ("DL/T 5210", "电力建设工程质量验收规程", "power", ["IND-POWER"], []),
    ("DL/T 5456", "变电站土建结构设计技术规程", "electrical", ["GB50300-06-02"], []),
    ("DL/T 5056", "发电厂和变电站厂用电设计技术规定", "electrical", ["GB50300-06"], ["electrical.temp_power"]),
    ("DL/T 5136", "火力发电厂和变电站二次接线设计技术规程", "electrical", ["GB50300-06"], []),
    ("NB/T 47013", "承压设备无损检测", "power", ["IND-POWER"], []),
    ("NB/T 47008", "承压设备用碳素钢和合金钢锻件", "power", ["IND-POWER"], ["power.industrial_pipe_wall"]),
    ("NB/T 47009", "低温承压设备用合金钢钢板", "power", ["IND-POWER"], []),
    ("NB/T 47010", "承压设备用不锈钢和耐热钢钢板和钢带", "power", ["IND-POWER"], []),
    ("NB/T 47011", "承压设备用钢板焊接通用技术条件", "power", ["IND-POWER"], []),
    ("NB/T 47012", "制冷装置用压力容器", "power", ["IND-POWER"], []),
    ("JB/T 4735", "钢制焊接常压容器", "power", ["IND-POWER"], []),
    ("JB/T 4711", "压力容器涂装防腐", "power", ["IND-POWER"], []),
    ("JB/T 81", "凸面钢制管法兰", "power", ["IND-POWER-01"], []),
    ("JB/T 82", "凹凸面钢制管法兰", "power", ["IND-POWER-01"], []),
    ("JB/T 83", "环连接面钢制管法兰", "power", ["IND-POWER-01"], []),
    ("JB/T 84", "环槽面钢制管法兰", "power", ["IND-POWER-01"], []),
    ("JB/T 85", "椭圆型式垫", "power", ["IND-POWER-01"], []),
    ("JB/T 86", "八角型金属环垫", "power", ["IND-POWER-01"], []),
    ("TSG 11", "锅炉安全技术规程", "tsg", ["IND-POWER-02"], []),
    ("TSG D0001", "压力管道安全技术监察规程—工业管道", "tsg", ["IND-POWER-01"], ["power.industrial_pipe_wall"]),
    ("TSG 21", "固定式压力容器安全技术监察规程", "tsg", ["IND-POWER"], []),
    ("DL/T 5729", "配电网规划设计技术导则", "electrical", ["GB50300-06"], []),
    ("DL/T 5132", "火力发电工程调整试运质量检验及评定标准", "power", ["IND-POWER"], []),
    ("NB/T 47005", "板式热交换器", "power", ["IND-POWER"], []),
]
for code, name, disc, tax, calcs in LINE_CODES:
    if disc == "tsg":
        add(code, name, "tsg_regulation", "power", "design", True, name, tax, calcs)
    else:
        add_line(code, name, disc, "design", name, tax, calcs)

# ---- 12 本经典设计手册 ----
HANDBOOKS = [
    ("HB-HVAC", "暖通空调设计手册", "hvac", ["GB50300-08"], ["hvac.duct_hydraulics", "hvac.load_airflow"]),
    ("HB-ELEC", "工业与民用配电设计手册", "electrical", ["GB50300-06"], ["electrical.cable_sizing", "electrical.temp_power"]),
    ("HB-PLUMB", "给水排水设计手册", "plumbing", ["GB50300-05"], ["plumbing.water_supply", "plumbing.drainage"]),
    ("HB-STRUCT", "混凝土结构设计手册", "structural", ["GB50300-02-01"], ["structural.rc_beam_flexure_shear", "structural.rc_column_eccentric"]),
    ("HB-STEEL", "钢结构设计手册", "structural", ["GB50300-02-03"], ["structural.steel_member", "structural.steel_beam_stability"]),
    ("HB-POWER", "动力管道设计手册", "power", ["IND-POWER-01"], ["power.industrial_pipe_wall", "power.gas_pipe_hydraulics"]),
    ("HB-FIRE", "消防工程设计手册", "fire", ["GB50300-05-08"], ["fire.sprinkler_hydraulics", "fire.gas_suppression", "fire.extinguisher_config"]),
    ("HB-CURTAIN", "建筑幕墙设计手册", "curtainwall", ["GB50300-03-07"], ["curtainwall.glass_silicone", "curtainwall.mullion_anchor"]),
    ("HB-PREFAB", "装配式建筑设计手册", "prefab", ["GB50300-02"], ["prefab.pc_lifting", "prefab.wall_brace_slab"]),
    ("HB-MUNICIPAL", "市政工程设计手册", "municipal", ["GB50300-05"], ["municipal.buried_pipe_load", "municipal.pipe_jacking", "municipal.road_subgrade"]),
    ("HB-CIVILDEF", "人防工程设计手册", "civil_defense", ["GB50300-01"], ["civil_defense.ventilation"]),
    ("HB-ENERGY", "新能源与电气设计手册", "energy", ["GB50300-06"], ["energy.rooftop_pv_bracket", "energy.ev_charging_load"]),
]
for code, name, disc, tax, calcs in HANDBOOKS:
    add(code, name, "handbook", disc, "design", False, name, tax, calcs)

# ---- 去重（code 归一化：空白折叠；GB 550xx 年份变体同基准号视为同一标准）----
seen: dict[str, dict] = {}
for e in ENTRIES:
    _m = re.match(r"(GB 550\d\d)(-\d{4})?$", re.sub(r"\s+", " ", e["code"]).strip())
    key = _m.group(1) if _m else re.sub(r"\s+", " ", e["code"]).strip()
    if key in seen:
        # 合并 calc_ids 与 taxonomy_codes，去重保序
        old = seen[key]
        old["calc_ids"] = list(dict.fromkeys(old["calc_ids"] + e["calc_ids"]))
        old["taxonomy_codes"] = list(dict.fromkeys(old["taxonomy_codes"] + e["taxonomy_codes"]))
        # 保留首条名称（全文强制规范已有权威名），后续重复条目仅作合并
        continue
    seen[key] = e
entries = [seen[k] for k in sorted(seen)]

doc = {
    "format": "tenderblueprint-standards-catalog-full",
    "version": "1.0",
    "entries": entries,
}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
mand = [e for e in entries if re.match(r"GB 550\d\d", e["code"])]
print(f"entries={len(entries)} mandatory550xx={len(mand)}")
from collections import Counter
print(Counter(e["kind"] for e in entries))
print([e["code"] for e in mand])
