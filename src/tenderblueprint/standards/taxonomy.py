"""国标专业分类体系（C1）：GB/T 50502、GB 50300、危大工程与工业补充。

事实源：GB/T 50502-2009 施工组织设计、GB 50300-2013 十大分部、住建部
37 号令/建办质〔2018〕31 号危大工程清单、GB 50235/GB 50273/GB 50093。
每节点含 code/name/level/parent_code/standard_ref/discipline/is_hazardous/
calc_ids/legacy_units/aliases。42 类旧单元通过 legacy_units 全量映射，
保证 map_legacy_unit_to_gb 无遗漏。

仅用标准库，UTF-8。分类为结构归属，不替代项目级方案判定。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TaxonomyNode:
    code: str
    name: str
    level: int
    parent_code: str | None
    standard_ref: str
    discipline: str
    is_hazardous: bool = False
    calc_ids: tuple[str, ...] = ()
    legacy_units: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "name": self.name,
            "level": self.level,
            "parent_code": self.parent_code,
            "standard_ref": self.standard_ref,
            "discipline": self.discipline,
            "is_hazardous": self.is_hazardous,
            "calc_ids": list(self.calc_ids),
            "legacy_units": list(self.legacy_units),
            "aliases": list(self.aliases),
        }


def _n(code, name, level, parent, ref, discipline, hazardous=False, calc_ids=(), legacy=(), aliases=()):
    return TaxonomyNode(code, name, level, parent, ref, discipline, hazardous, tuple(calc_ids), tuple(legacy), tuple(aliases))


_NODES: tuple[TaxonomyNode, ...] = (
    # ---- 施工组织设计大类 GB/T 50502-2009 ----
    _n("ORG", "施工组织设计", 1, None, "GB/T 50502-2009", "organization", aliases=("施工组织设计",)),
    _n("ORG-01", "工程概况", 2, "ORG", "GB/T 50502-2009", "organization", aliases=("工程概况",)),
    _n("ORG-02", "施工部署", 2, "ORG", "GB/T 50502-2009", "organization", legacy=("总体部署", "区段流水", "专业交接"), aliases=("总体部署", "区段流水", "专业交接")),
    _n("ORG-03", "施工进度计划及保障", 2, "ORG", "GB/T 50502-2009", "organization", legacy=("进度保障",), aliases=("进度计划", "进度保障")),
    _n("ORG-04", "施工准备与资源配置计划", 2, "ORG", "GB/T 50502-2009", "organization", calc_ids=("safety.temp_water_supply",), legacy=("施工准备", "资源计划"), aliases=("施工准备", "资源配置", "资源计划")),
    _n("ORG-05", "施工现场平面布置", 2, "ORG", "GB/T 50502-2009", "organization", calc_ids=("safety.temp_wall_wind",), legacy=("阶段平面",), aliases=("施工平面", "平面布置", "阶段平面")),
    _n("ORG-06", "主要施工管理计划", 2, "ORG", "GB/T 50502-2009", "organization", calc_ids=("safety.protection_shed",), legacy=("安全文明", "作业风险", "质量计划", "样板管理", "质量通病", "环境保护", "扬尘治理", "绿色施工", "成品保护"), aliases=("质量计划", "安全文明", "绿色施工", "成品保护", "样板", "质量通病")),
    _n("ORG-07", "季节性施工与应急管理", 2, "ORG", "GB/T 50502-2009", "organization", calc_ids=("safety.winter_concrete_thermal",), legacy=("防疫", "防暑降温", "防寒防冻", "冬期施工", "防台风", "防汛", "雨季施工", "应急组织"), aliases=("冬期施工", "雨季施工", "应急", "防汛", "防台风")),
    _n("ORG-08", "竣工验收与移交保修", 2, "ORG", "GB/T 50502-2009", "organization", legacy=("移交保修",), aliases=("竣工验收", "移交保修")),
    # ---- GB 50300 十大分部 ----
    _n("GB50300-01", "地基与基础", 1, None, "GB 50300-2013", "civil", calc_ids=("safety.excavation_dewatering", "structural.shallow_foundation", "rebar.foundation_takeoff", "structural.pile_group_settlement", "civil_defense.ventilation", "safety.pit_integration_contract", "safety.pit_support_section_capacity", "safety.pit_support_embedment", "safety.pit_support_anchor", "safety.pit_support_steel_strut", "safety.pit_support_brace_rc", "safety.pit_support_corner_brace", "safety.pit_support_column", "safety.pit_support_strut_assembly", "safety.pit_support_stacked"), legacy=("土方",), aliases=("地基与基础", "基坑", "土方")),
    _n("GB50300-01-01", "地基", 3, "GB50300-01", "GB 50300-2013", "civil"),
    _n("GB50300-01-02", "基础", 3, "GB50300-01", "GB 50300-2013", "civil"),
    _n("GB50300-01-03", "基坑支护", 3, "GB50300-01", "GB 50300-2013", "civil", hazardous=True, calc_ids=("safety.cantilever_pile", "safety.gravity_retaining", "safety.soil_nail_wall", "safety.pit_integration_sieving", "safety.pit_integration_index", "safety.pit_ground_cement_soil_wall", "safety.pit_ground_deformation_interface", "safety.pit_ground_gravity_stability", "safety.pit_ground_layered_pressure", "safety.pit_ground_manual_dug_pile", "safety.pit_ground_prestressed_anchor", "safety.pit_ground_soil_nail_composite")),
    _n("GB50300-01-04", "地下水控制", 3, "GB50300-01", "GB 50300-2013", "civil", calc_ids=("safety.confined_water_heave", "safety.pit_water_sump_inflow", "safety.pit_water_sump_volume", "safety.pit_water_curtain_seepage", "safety.pit_water_large_well_yield", "safety.pit_water_wellpoint_spacing", "safety.pit_water_confined_depressurization", "safety.pit_water_heave_staged", "safety.pit_water_dewatering_settlement", "safety.pit_water_recharge_recovery", "safety.pit_water_theis_drawdown", "safety.pit_water_piping_gradient", "safety.pit_ground_pit_heave")),
    _n("GB50300-01-05", "土方", 3, "GB50300-01", "GB 50300-2013", "civil", aliases=("土方",)),
    _n("GB50300-01-06", "边坡", 3, "GB50300-01", "GB 50300-2013", "civil", calc_ids=("safety.slope_stability", "safety.pit_ground_rock_anchor_shotcrete", "safety.pit_ground_slope_circular", "safety.pit_ground_slope_foldline", "safety.pit_ground_slope_planar")),
    _n("GB50300-01-07", "地下防水", 3, "GB50300-01", "GB 50300-2013", "civil"),
    _n("GB50300-02", "主体结构", 1, None, "GB 50300-2013", "structural", calc_ids=("structural.rc_beam_flexure_shear", "structural.seismic_base_shear", "structural.rebar_anchorage_lap", "structural.rebar_substitution", "structural.anchor_bolt", "rebar.column_takeoff", "rebar.beam_takeoff", "rebar.slab_takeoff", "rebar.shear_wall_takeoff", "rebar.foundation_takeoff", "rebar.stair_takeoff", "rebar.cutting_stock", "structural.core_wall_axial_edge", "structural.shear_wall_section", "structural.coupling_beam", "structural.highrise_stability_drift", "structural.load_combination", "structural.highrise_wind_load", "structural.steel_beam_stability", "structural.steel_plate_compactness", "structural.steel_panel_zone", "structural.steel_column_base", "structural.space_truss_ball_joint", "structural.portal_frame_rafter", "structural.cfst_column", "structural.src_column", "structural.composite_beam_stud", "structural.prestressed_beam", "structural.pile_group_settlement", "structural.seismic_isolation_bearing", "structural.rc_strengthening_cfrp", "prefab.pc_lifting", "safety.scaffold_fastener"), legacy=("钢筋", "模板", "混凝土", "砌体"), aliases=("主体结构", "混凝土结构")),
    _n("GB50300-02-01", "混凝土结构", 3, "GB50300-02", "GB 50300-2013", "structural", calc_ids=("safety.formwork", "safety.mass_concrete_thermal", "structural.rc_column_eccentric", "structural.rc_crack_deflection", "structural.rc_punching_shear", "structural.two_way_slab", "structural.stair_slab", "structural.core_wall_axial_edge", "structural.shear_wall_section", "structural.coupling_beam", "structural.highrise_stability_drift", "structural.load_combination", "structural.highrise_wind_load", "structural.prestressed_beam", "structural.seismic_isolation_bearing", "structural.rc_strengthening_cfrp", "inspection.rebound_strength", "prefab.pc_lifting", "prefab.wall_brace_slab", "safety.concrete_pumping", "safety.formwork_beam", "safety.formwork_column", "safety.formwork_wall", "structural.lintel_canopy", "structural.rc_beam_flexure_shear"), aliases=("混凝土",)),
    _n("GB50300-02-02", "砌体结构", 3, "GB50300-02", "GB 50300-2013", "structural", calc_ids=("structural.masonry_bearing", "structural.lintel_canopy"), aliases=("砌体",)),
    _n("GB50300-02-03", "钢结构", 3, "GB50300-02", "GB 50300-2013", "structural", calc_ids=("structural.steel_member", "structural.high_strength_bolt", "structural.steel_purlin", "structural.steel_beam_stability", "structural.steel_plate_compactness", "structural.steel_panel_zone", "structural.steel_column_base", "structural.space_truss_ball_joint", "structural.portal_frame_rafter", "structural.composite_beam_stud", "safety.bailey_beam", "structural.steel_bracket"), legacy=("钢结构",), aliases=("钢结构",)),
    _n("GB50300-02-04", "钢管混凝土结构", 3, "GB50300-02", "GB 50300-2013", "structural", calc_ids=("structural.cfst_column",)),
    _n("GB50300-02-05", "型钢混凝土结构", 3, "GB50300-02", "GB 50300-2013", "structural", calc_ids=("structural.src_column",)),
    _n("GB50300-02-06", "铝合金结构", 3, "GB50300-02", "GB 50300-2013", "structural"),
    _n("GB50300-03", "建筑装饰装修", 1, None, "GB 50300-2013", "decoration", calc_ids=("arch.stair_geometry", "arch.egress_daylighting", "arch.acoustics_reverberation"), legacy=("隔墙", "吊顶", "地坪", "装修改造"), aliases=("装饰装修", "装修")),
    _n("GB50300-03-01", "地面", 3, "GB50300-03", "GB 50300-2013", "decoration", aliases=("地坪", "地面")),
    _n("GB50300-03-02", "抹灰", 3, "GB50300-03", "GB 50300-2013", "decoration"),
    _n("GB50300-03-03", "门窗", 3, "GB50300-03", "GB 50300-2013", "decoration"),
    _n("GB50300-03-04", "吊顶", 3, "GB50300-03", "GB 50300-2013", "decoration", aliases=("吊顶",)),
    _n("GB50300-03-05", "轻质隔墙", 3, "GB50300-03", "GB 50300-2013", "decoration", aliases=("隔墙",)),
    _n("GB50300-03-06", "饰面板(砖)", 3, "GB50300-03", "GB 50300-2013", "decoration"),
    _n("GB50300-03-07", "幕墙", 3, "GB50300-03", "GB 50300-2013", "decoration", calc_ids=("curtainwall.glass_silicone", "curtainwall.mullion_anchor"), legacy=("幕墙",), hazardous=True, aliases=("幕墙",)),
    _n("GB50300-03-08", "涂饰", 3, "GB50300-03", "GB 50300-2013", "decoration"),
    _n("GB50300-03-09", "细部", 3, "GB50300-03", "GB 50300-2013", "decoration"),
    _n("GB50300-03-10", "装修改造", 3, "GB50300-03", "GB 50300-2013", "decoration", aliases=("装修改造",)),
    _n("GB50300-04", "建筑屋面", 1, None, "GB 50300-2013", "roofing", calc_ids=("plumbing.roof_rainwater", "energy.rooftop_pv_bracket"), legacy=("屋面防水",), aliases=("屋面", "防水")),
    _n("GB50300-04-01", "基层与保护层", 3, "GB50300-04", "GB 50300-2013", "roofing"),
    _n("GB50300-04-02", "保温与隔热", 3, "GB50300-04", "GB 50300-2013", "roofing"),
    _n("GB50300-04-03", "防水与密封", 3, "GB50300-04", "GB 50300-2013", "roofing", aliases=("防水",)),
    _n("GB50300-04-04", "瓦面与板面", 3, "GB50300-04", "GB 50300-2013", "roofing"),
    _n("GB50300-04-05", "细部构造", 3, "GB50300-04", "GB 50300-2013", "roofing"),
    _n("GB50300-05", "建筑给水排水及供暖", 1, None, "GB 50300-2013", "plumbing", calc_ids=("plumbing.pressure_test", "plumbing.stormwater_runoff", "plumbing.roof_rainwater", "plumbing.septic_grease_tank", "plumbing.hot_water_demand", "fire.sprinkler_hydraulics", "fire.extinguisher_config", "fire.gas_suppression", "mep.seismic_bracing", "municipal.road_subgrade", "municipal.sponge_runoff", "hvac.radiator_floor_heating"), legacy=("给排水", "消防"), aliases=("给排水", "供暖", "消防给水")),
    _n("GB50300-05-01", "室内给水", 3, "GB50300-05", "GB 50300-2013", "plumbing", calc_ids=("plumbing.water_supply",)),
    _n("GB50300-05-02", "室内排水", 3, "GB50300-05", "GB 50300-2013", "plumbing", calc_ids=("plumbing.drainage",)),
    _n("GB50300-05-03", "室内热水", 3, "GB50300-05", "GB 50300-2013", "plumbing"),
    _n("GB50300-05-04", "建筑中水与泳池", 3, "GB50300-05", "GB 50300-2013", "plumbing"),
    _n("GB50300-05-05", "室内采暖", 3, "GB50300-05", "GB 50300-2013", "plumbing"),
    _n("GB50300-05-06", "室外给排水及供热管道", 3, "GB50300-05", "GB 50300-2013", "plumbing"),
    _n("GB50300-05-07", "饮用水", 3, "GB50300-05", "GB 50300-2013", "plumbing"),
    _n("GB50300-05-08", "消防给水", 3, "GB50300-05", "GB 50300-2013", "plumbing", calc_ids=("fire.sprinkler_hydraulics", "fire.extinguisher_config", "fire.gas_suppression", "plumbing.fire_water", "safety.temp_water_supply"), aliases=("消防",)),
    _n("GB50300-06", "建筑电气", 1, None, "GB 50300-2013", "electrical", calc_ids=("electrical.temp_power", "electrical.lightning_risk", "electrical.reactive_short_circuit", "mep.seismic_bracing", "energy.ev_charging_load", "electrical.tray_fill"), legacy=("电气",), aliases=("电气", "供配电")),
    _n("GB50300-06-01", "室外电气", 3, "GB50300-06", "GB 50300-2013", "electrical"),
    _n("GB50300-06-02", "变配电室", 3, "GB50300-06", "GB 50300-2013", "electrical"),
    _n("GB50300-06-03", "供电电源及低压配电", 3, "GB50300-06", "GB 50300-2013", "electrical", calc_ids=("electrical.cable_sizing",)),
    _n("GB50300-06-04", "电力照明", 3, "GB50300-06", "GB 50300-2013", "electrical", calc_ids=("electrical.lighting",)),
    _n("GB50300-06-05", "备用和不间断电源", 3, "GB50300-06", "GB 50300-2013", "electrical"),
    _n("GB50300-06-06", "防雷及接地", 3, "GB50300-06", "GB 50300-2013", "electrical", calc_ids=("electrical.grounding",)),
    _n("GB50300-07", "智能建筑", 1, None, "GB 50300-2013", "automation", legacy=("弱电",), aliases=("智能建筑", "弱电", "BA")),
    _n("GB50300-07-01", "通信网络", 3, "GB50300-07", "GB 50300-2013", "automation"),
    _n("GB50300-07-02", "信息安全", 3, "GB50300-07", "GB 50300-2013", "automation"),
    _n("GB50300-07-03", "信息化应用", 3, "GB50300-07", "GB 50300-2013", "automation"),
    _n("GB50300-07-04", "建筑设备管理系统", 3, "GB50300-07", "GB 50300-2013", "automation", calc_ids=("automation.ddc_io",)),
    _n("GB50300-07-05", "公共安全", 3, "GB50300-07", "GB 50300-2013", "automation"),
    _n("GB50300-07-06", "机房工程", 3, "GB50300-07", "GB 50300-2013", "automation", calc_ids=("automation.ups_battery",)),
    _n("GB50300-07-07", "综合布线", 3, "GB50300-07", "GB 50300-2013", "automation"),
    _n("GB50300-07-08", "防雷接地", 3, "GB50300-07", "GB 50300-2013", "automation"),
    _n("GB50300-08", "通风与空调", 1, None, "GB 50300-2013", "hvac", calc_ids=("hvac.duct_hydraulics", "hvac.load_airflow", "hvac.insulation_anticondensation", "hvac.duct_leakage", "hvac.psychrometrics", "hvac.smoke_control", "hvac.radiator_floor_heating", "mep.seismic_bracing", "hvac.cleanroom_airflow"), legacy=("暖通",), aliases=("通风", "空调", "暖通")),
    _n("GB50300-08-01", "送排风", 3, "GB50300-08", "GB 50300-2013", "hvac"),
    _n("GB50300-08-02", "防排烟", 3, "GB50300-08", "GB 50300-2013", "hvac"),
    _n("GB50300-08-03", "除尘", 3, "GB50300-08", "GB 50300-2013", "hvac"),
    _n("GB50300-08-04", "空调系统", 3, "GB50300-08", "GB 50300-2013", "hvac"),
    _n("GB50300-08-05", "净化空调", 3, "GB50300-08", "GB 50300-2013", "hvac", calc_ids=("hvac.cleanroom_airflow",)),
    _n("GB50300-08-06", "空调水系统", 3, "GB50300-08", "GB 50300-2013", "hvac", calc_ids=("hvac.water_hydraulics",)),
    _n("GB50300-08-07", "制冷设备及系统", 3, "GB50300-08", "GB 50300-2013", "hvac"),
    _n("GB50300-08-08", "系统调试", 3, "GB50300-08", "GB 50300-2013", "hvac"),
    _n("GB50300-09", "建筑节能", 1, None, "GB 50300-2013", "energy", calc_ids=("arch.envelope_u_value",)),
    _n("GB50300-10", "电梯", 1, None, "GB 50300-2013", "elevator"),
    # ---- 工业与动力/自动化补充 ----
    _n("IND-POWER", "动力工程", 1, None, "GB 50235-2010", "power", calc_ids=("industrial.machine_foundation",), aliases=("动力", "工业管道", "锅炉")),
    _n("IND-POWER-01", "工业金属管道", 2, "IND-POWER", "GB 50235-2010", "power", calc_ids=("power.industrial_pipe_wall", "power.gas_pipe_hydraulics", "municipal.buried_pipe_load", "municipal.pipe_jacking", "power.steam_expansion", "power.pipe_support_span")),
    _n("IND-POWER-02", "锅炉及换热站", 2, "IND-POWER", "GB 50273-2022", "power"),
    _n("IND-POWER-03", "压缩空气站", 2, "IND-POWER", "GB 50029-2014", "power", calc_ids=("power.compressed_air",)),
    _n("IND-AUTO", "自动化仪表与控制工程", 1, None, "GB 50093-2013", "automation", calc_ids=("automation.control_loop",), aliases=("自动化", "仪表", "自控")),
    _n("IND-AUTO-01", "取源部件", 2, "IND-AUTO", "GB 50093-2013", "automation"),
    _n("IND-AUTO-02", "控制阀与执行机构", 2, "IND-AUTO", "GB 50093-2013", "automation", calc_ids=("automation.valve_cv",)),
    _n("IND-AUTO-03", "仪表管线", 2, "IND-AUTO", "GB 50093-2013", "automation"),
    _n("IND-AUTO-04", "DCS/PLC控制系统调试", 2, "IND-AUTO", "GB 50093-2013", "automation"),
    # ---- 危大工程 ----
    _n("WD-01", "基坑工程", 1, None, "建办质〔2018〕31号", "safety", hazardous=True, calc_ids=("safety.excavation_dewatering", "safety.slope_stability", "safety.cantilever_pile", "safety.soil_nail_wall", "safety.gravity_retaining", "safety.confined_water_heave", "safety.hazardous_classifier", "safety.pit_integration_contract", "safety.pit_integration_sieving", "safety.pit_integration_index", "safety.pit_support_section_capacity", "safety.pit_support_embedment", "safety.pit_support_anchor", "safety.pit_support_steel_strut", "safety.pit_support_brace_rc", "safety.pit_support_corner_brace", "safety.pit_support_column", "safety.pit_support_strut_assembly", "safety.pit_support_stacked", "safety.pit_water_sump_inflow", "safety.pit_water_sump_volume", "safety.pit_water_curtain_seepage", "safety.pit_water_large_well_yield", "safety.pit_water_wellpoint_spacing", "safety.pit_water_confined_depressurization", "safety.pit_water_heave_staged", "safety.pit_water_dewatering_settlement", "safety.pit_water_recharge_recovery", "safety.pit_water_theis_drawdown", "safety.pit_water_piping_gradient", "safety.pit_ground_cement_soil_wall", "safety.pit_ground_deformation_interface", "safety.pit_ground_gravity_stability", "safety.pit_ground_layered_pressure", "safety.pit_ground_manual_dug_pile", "safety.pit_ground_pit_heave", "safety.pit_ground_prestressed_anchor", "safety.pit_ground_rock_anchor_shotcrete", "safety.pit_ground_slope_circular", "safety.pit_ground_slope_foldline", "safety.pit_ground_slope_planar", "safety.pit_ground_soil_nail_composite"), aliases=("基坑",)),
    _n("WD-02", "模板工程及支撑体系", 1, None, "建办质〔2018〕31号", "safety", hazardous=True, calc_ids=("safety.formwork", "safety.scaffold_disklock", "safety.scaffold_bowl", "safety.formwork_beam", "safety.formwork_column", "safety.formwork_wall", "safety.basement_roof_reshore", "safety.bailey_beam", "safety.hazardous_classifier"), aliases=("模板", "支撑体系")),
    _n("WD-03", "起重吊装及起重机械安装拆卸", 1, None, "建办质〔2018〕31号", "safety", hazardous=True, calc_ids=("safety.hoisting_rigging", "safety.tower_crane_foundation", "safety.tower_crane_pile", "safety.tower_crane_crossbeam", "safety.tower_crane_attachment", "safety.hoist_foundation", "safety.dual_crane_lift", "safety.ground_anchor_winch", "safety.hazardous_classifier"), aliases=("起重吊装", "塔吊")),
    _n("WD-04", "脚手架工程", 1, None, "建办质〔2018〕31号", "safety", hazardous=True, calc_ids=("safety.scaffold_fastener", "safety.scaffold_disklock", "safety.cantilever_scaffold", "safety.scaffold_bowl", "safety.scaffold_portal", "safety.climbing_scaffold", "safety.suspended_basket", "safety.unloading_platform", "safety.protection_shed", "safety.hazardous_classifier"), aliases=("脚手架", "悬挑")),
    _n("WD-05", "拆除工程", 1, None, "建办质〔2018〕31号", "safety", hazardous=True, calc_ids=("safety.hazardous_classifier",), aliases=("拆除",)),
    _n("WD-06", "暗挖工程", 1, None, "建办质〔2018〕31号", "safety", hazardous=True, calc_ids=("safety.hazardous_classifier",), aliases=("暗挖",)),
    _n("WD-07", "其他危大工程", 1, None, "建办质〔2018〕31号", "safety", hazardous=True, calc_ids=("safety.temp_wall_wind", "safety.blasting_safety", "safety.hazardous_classifier"), aliases=("幕墙", "钢结构", "人工挖孔桩")),
    _n("WD-08", "施工现场临时用电", 1, None, "JGJ/T 46-2024", "electrical", hazardous=True, calc_ids=("electrical.temp_power",), aliases=("临时用电",)),
)

_BY_CODE = {n.code: n for n in _NODES}
# 42 单元 -> 国标节点（二级大类优先，保证每个旧单元有确定归属）。
_LEGACY_MAP: dict[str, str] = {}
for _node in _NODES:
    for _u in _node.legacy_units:
        _LEGACY_MAP.setdefault(_u, _node.code)
# 补充直接映射：屋面防水->GB50300-04, 模板->GB50300-02-01 等已在 legacy_units 中声明。
_LEGACY_MAP.update({
    "模板": "GB50300-02-01",
    "钢筋": "GB50300-02",
    "混凝土": "GB50300-02-01",
    "砌体": "GB50300-02-02",
    "土方": "GB50300-01-05",
    "隔墙": "GB50300-03-05",
    "吊顶": "GB50300-03-04",
    "地坪": "GB50300-03-01",
    "装修改造": "GB50300-03",
    "屋面防水": "GB50300-04",
    "成品保护": "ORG-06",
})


def get_taxonomy_tree() -> list[dict]:
    """返回分类树（根节点含 children）。"""
    def build(code: str | None) -> list[dict]:
        out = []
        for n in _NODES:
            if n.parent_code == code:
                d = n.to_dict()
                d["children"] = build(n.code)
                out.append(d)
        return out
    return build(None)


def get_node(code: str) -> TaxonomyNode:
    if code not in _BY_CODE:
        raise KeyError(f"未知 taxonomy code: {code}")
    return _BY_CODE[code]


def list_nodes(discipline: str | None = None, hazardous_only: bool = False) -> list[TaxonomyNode]:
    out = list(_NODES)
    if discipline is not None:
        out = [n for n in out if n.discipline == discipline]
    if hazardous_only:
        out = [n for n in out if n.is_hazardous]
    return out


def map_legacy_unit_to_gb(unit_name: str) -> str:
    """42 类旧单元名 -> 国标节点 code；无映射抛 KeyError。"""
    if unit_name not in _LEGACY_MAP:
        raise KeyError(f"未知 legacy unit: {unit_name}")
    return _LEGACY_MAP[unit_name]


def classify_topics_gb(topics) -> list[dict]:
    """按主题关键词归类到国标节点（长别名优先，避免短词抢占）。"""
    text = " ".join(str(t) for t in (topics or []))
    if not text.strip():
        return []
    matched: list[TaxonomyNode] = []
    for n in sorted(_NODES, key=lambda x: -max((len(a) for a in x.aliases), default=0)):
        hay = [n.name, *n.aliases]
        if any(a and a in text for a in hay):
            matched.append(n)
    # 去除被子节点覆盖的父节点仅当已有更具体的子节点命中时保留父节点亦可；报告中均列示。
    return [{"code": n.code, "name": n.name, "discipline": n.discipline, "standard_ref": n.standard_ref} for n in matched[:20]]


def build_gb_coverage_report(modules=None) -> dict:
    """按国标大类统计模块覆盖与计算器关联（modules 可为含 topics 的 dict 列表）。"""
    modules = list(modules or [])
    nodes = [n.to_dict() for n in _NODES]
    # 每个节点：关联模块数（按 topics 命中别名/名称计入该节点）。
    rows = []
    for n in _NODES:
        keys = [n.name, *n.aliases]
        count = 0
        for m in modules:
            topics = " ".join(str(t) for t in (m.get("topics") or []) if t)
            if any(k and k in topics for k in keys):
                count += 1
        rows.append({**n.to_dict(), "module_count": count, "covered": count > 0})
    roots = [r for r in rows if r["level"] == 1]
    return {
        "format": "tenderblueprint-gb-coverage",
        "format_version": "1.0",
        "node_count": len(nodes),
        "hazardous_count": sum(1 for n in _NODES if n.is_hazardous),
        "calc_linked_nodes": sum(1 for n in _NODES if n.calc_ids),
        "root_summary": [
            {"code": r["code"], "name": r["name"], "module_count": r["module_count"], "covered": r["covered"]}
            for r in roots
        ],
        "nodes": rows,
        "legacy_map_size": len(_LEGACY_MAP),
    }


__all__ = [
    "TaxonomyNode",
    "get_taxonomy_tree",
    "get_node",
    "list_nodes",
    "map_legacy_unit_to_gb",
    "classify_topics_gb",
    "build_gb_coverage_report",
]
