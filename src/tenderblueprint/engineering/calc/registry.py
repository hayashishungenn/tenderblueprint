"""工程计算注册表（C4-1/C6–C20 + S86–S95 集成）：168 个计算器统一注册与分发。

所有子领域模块为硬依赖；导入错误显式抛出并记录不可用项，禁止宽泛 except 静默省略已声明功能。
"""
from __future__ import annotations

import copy
import importlib

from . import automation, electrical, hvac, pit_integration, plumbing, power, rebar_takeoff, safety, safety_crane, safety_excavation, safety_formwork, safety_scaffold, safety_site, specialty_civil_ext, specialty_ext, structural, structural_composite_iso, structural_highrise, structural_rc, structural_steel_adv, structural_tssd, tangent_arch_hvac, tangent_plumb_elec
from .base import EngineeringCalcError


REGISTRY_UNAVAILABLE: dict[str, str] = {}


def _entry(calc_id, discipline, gb_codes, refs, title, required, func):
    if not isinstance(calc_id, str) or not calc_id.strip():
        raise EngineeringCalcError("invalid_registration", "calc_id 必须为非空字符串")
    if not isinstance(discipline, str) or not discipline.strip():
        raise EngineeringCalcError("invalid_registration", f"{calc_id}: discipline 必须为非空字符串")
    if not isinstance(title, str) or not title.strip():
        raise EngineeringCalcError("invalid_registration", f"{calc_id}: title 必须为非空字符串")
    if not callable(func):
        raise EngineeringCalcError("invalid_registration", f"{calc_id}: func 必须可调用")
    if isinstance(required, (str, bytes)) or not isinstance(required, (list, tuple)):
        raise EngineeringCalcError("invalid_registration", f"{calc_id}: required_params 必须为字符串数组")
    req = [x.strip() if isinstance(x, str) else x for x in required]
    if not req and discipline.strip() == "safety":
        raise EngineeringCalcError("invalid_registration", f"{calc_id}: 安全计算须声明必填参数")
    if any(not isinstance(x, str) or not x.strip() for x in req) or len(set(req)) != len(req):
        raise EngineeringCalcError("invalid_registration", f"{calc_id}: required_params 须为不重复非空字符串")
    if not isinstance(gb_codes, (list, tuple)) or not isinstance(refs, (list, tuple)):
        raise EngineeringCalcError("invalid_registration", f"{calc_id}: gb_codes/standard_refs 必须为数组")
    gb = [x.strip() if isinstance(x, str) else x for x in gb_codes]
    rf = [x.strip() if isinstance(x, str) else x for x in refs]
    if not gb or any(not isinstance(x, str) or not x.strip() for x in gb):
        raise EngineeringCalcError("invalid_registration", f"{calc_id}: gb_codes 须为非空字符串数组")
    if not rf or any(not isinstance(x, str) or not x.strip() for x in rf):
        raise EngineeringCalcError("invalid_registration", f"{calc_id}: standard_refs 须为非空字符串数组")
    return {"calc_id": calc_id.strip(), "discipline": discipline.strip(), "gb_codes": gb,
            "standard_refs": rf, "title": title.strip(), "required_params": req,
            "registry_status": "registered",
            "formula_verification": "unverified_pending_professional_review",
            "_func": func}


_REGISTRY: dict[str, dict] = {}


def _reg(calc_id, discipline, gb_codes, refs, title, required, func):
    entry = _entry(calc_id, discipline, gb_codes, refs, title, required, func)
    calc_id = entry["calc_id"]
    if calc_id in _REGISTRY:
        raise EngineeringCalcError("duplicate_calc_id", f"重复注册 calc_id: {calc_id}")
    _REGISTRY[calc_id] = entry


_reg("safety.scaffold_fastener", "safety", ["WD-04", "GB50300-02"], ["JGJ 130-2011", "GB 55023-2022"], "扣件式落地脚手架", ["height_m", "step_m", "longitudinal_spacing_m", "transverse_spacing_m", "tube_spec", "vertical_load_kN_per_m2"], safety.scaffold_fastener)
_reg("safety.scaffold_disklock", "safety", ["WD-04", "WD-02"], ["JGJ/T 231-2021", "GB 55023-2022"], "盘扣式支撑架", ["height_m", "step_m", "tube_spec", "axial_load_kN"], safety.scaffold_disklock)
_reg("safety.cantilever_scaffold", "safety", ["WD-04"], ["JGJ 130-2011", "GB 50017-2017"], "型钢悬挑脚手架", ["section_spec", "cantilever_length_m", "anchor_length_m", "load_kN_per_m", "rope_diameter_mm", "rope_angle_deg"], safety.cantilever_scaffold)
_reg("safety.formwork", "safety", ["WD-02", "GB50300-02-01"], ["JGJ 162-2008"], "模板体系", ["pouring_speed_m_h", "temperature_C"], safety.formwork)
_reg("safety.tower_crane_foundation", "safety", ["WD-03"], ["JGJ/T 187-2019"], "塔吊基础", ["foundation_length_m", "foundation_width_m", "foundation_depth_m", "vertical_load_kN", "moment_kNm", "soil_capacity_kPa"], safety.tower_crane_foundation)
_reg("safety.excavation_dewatering", "safety", ["WD-01", "GB50300-01"], ["JGJ 120-2012"], "基坑土压力与降水", ["excavation_depth_m", "soil_unit_weight_kN_m3", "soil_friction_deg", "groundwater_depth_m", "aquifer_thickness_m", "permeability_m_d", "pit_length_m", "pit_width_m"], safety.excavation_dewatering)
_reg("safety.mass_concrete_thermal", "safety", ["GB50300-02-01"], ["GB 50496-2018"], "大体积混凝土温控", ["cement_per_m3_kg", "cement_heat_kJ_kg", "concrete_density_kg_m3", "specific_heat_kJ_kgK", "inlet_temp_C", "ambient_temp_C", "thickness_m"], safety.mass_concrete_thermal)
_reg("safety.winter_concrete_thermal", "safety", ["ORG-07"], ["JGJ/T 104-2011"], "冬期施工混凝土热工", ["water_per_m3_kg", "cement_per_m3_kg", "aggregate_temp_C", "water_temp_C", "ambient_temp_C"], safety.winter_concrete_thermal)
_reg("safety.hoisting_rigging", "safety", ["WD-03"], ["JGJ 276", "GB/T 20118"], "起重吊装索具", ["lifted_weight_kN", "sling_legs", "sling_angle_deg", "rope_diameter_mm"], safety.hoisting_rigging)
_reg("structural.steel_member", "structural", ["GB50300-02-03"], ["GB 50017-2017"], "型钢构件", ["section_spec", "span_m"], structural.steel_member)
_reg("structural.anchor_bolt", "structural", ["GB50300-02"], ["GB 50010", "JGJ 145"], "锚栓拉剪复合", ["tensile_N", "shear_N_per_bolt"], structural.anchor_bolt)
_reg("structural.steel_bracket", "structural", ["GB50300-02-03"], ["GB 50017-2017"], "型钢牛腿角焊缝", ["vertical_load_kN", "eccentricity_m", "weld_thickness_mm", "weld_length_mm"], structural.steel_bracket)
_reg("hvac.duct_hydraulics", "hvac", ["GB50300-08"], ["GB 50736-2012"], "风管水力", ["airflow_m3_h", "duct_width_mm", "duct_height_mm", "duct_length_m"], hvac.duct_hydraulics)
_reg("hvac.water_hydraulics", "hvac", ["GB50300-08-06"], ["GB 50736-2012"], "空调水力与水泵", ["flow_m3_h", "pipe_inner_diameter_mm", "pipe_length_m"], hvac.water_hydraulics)
_reg("hvac.load_airflow", "hvac", ["GB50300-08"], ["GB 50736-2012"], "冷负荷与送风量", ["room_area_m2", "room_height_m", "cooling_load_kW", "supply_deltaT_K"], hvac.load_airflow)
_reg("hvac.insulation_anticondensation", "hvac", ["GB50300-08"], ["GB 50264", "GB 50736-2012"], "防结露保温", ["ambient_temp_C", "ambient_rh_percent", "pipe_inner_temp_C"], hvac.insulation_anticondensation)
_reg("hvac.duct_leakage", "hvac", ["GB50300-08"], ["GB 50243-2016"], "风管严密性", ["pressure_class", "duct_surface_area_m2", "measured_leakage_m3_h"], hvac.duct_leakage)
_reg("electrical.temp_power", "electrical", ["WD-08", "GB50300-06"], ["JGJ/T 46-2024"], "临时用电负荷", ["installed_power_kW", "demand_factor", "power_factor"], electrical.temp_power)
_reg("electrical.cable_sizing", "electrical", ["GB50300-06-03"], ["GB 50054", "JGJ/T 46-2024"], "电缆截面三控", ["section_mm2", "load_current_A", "length_m"], electrical.cable_sizing)
_reg("electrical.grounding", "electrical", ["GB50300-06-06"], ["JGJ/T 46-2024", "GB 50057"], "接地电阻", ["soil_resistivity_ohm_m", "rod_length_m", "rod_diameter_m"], electrical.grounding)
_reg("electrical.lighting", "electrical", ["GB50300-06-04"], ["GB 50034"], "照明照度", ["room_area_m2", "target_illuminance_lx", "utilization_factor", "maintenance_factor", "lamp_lumens_lm", "lamp_count"], electrical.lighting)
_reg("electrical.tray_fill", "electrical", ["GB50300-06"], ["GB 50303-2015"], "桥架填充率", ["tray_width_mm", "tray_depth_mm", "cable_outer_diameter_mm", "cable_count"], electrical.tray_fill)
_reg("plumbing.water_supply", "plumbing", ["GB50300-05-01"], ["GB 50015-2019"], "建筑给水", ["fixture_count_or_flow_L_s", "pipe_inner_diameter_mm", "pipe_length_m"], plumbing.water_supply)
_reg("plumbing.drainage", "plumbing", ["GB50300-05-02"], ["GB 50015-2019"], "重力排水", ["flow_L_s", "pipe_inner_diameter_mm", "slope_percent"], plumbing.drainage)
_reg("plumbing.fire_water", "plumbing", ["GB50300-05-08"], ["GB 50974-2014"], "消防给水", ["static_pressure_m", "design_flow_L_s", "pipe_length_m", "pipe_inner_diameter_mm"], plumbing.fire_water)
_reg("plumbing.pressure_test", "plumbing", ["GB50300-05"], ["GB 50242"], "管道水压试验", ["design_pressure_MPa"], plumbing.pressure_test)
_reg("power.steam_expansion", "power", ["IND-POWER-01"], ["GB 50235-2010"], "蒸汽管道热膨胀", ["pipe_length_m", "temp_low_C", "temp_high_C"], power.steam_expansion)
_reg("power.compressed_air", "power", ["IND-POWER-03"], ["GB 50029"], "压缩空气管道", ["flow_m3_min", "pipe_inner_diameter_mm", "pressure_bar", "pipe_length_m"], power.compressed_air)
_reg("power.pipe_support_span", "power", ["IND-POWER-01"], ["GB 50235-2010"], "管道支吊架跨距", ["pipe_outer_diameter_mm", "pipe_wall_mm", "span_m"], power.pipe_support_span)
_reg("automation.valve_cv", "automation", ["IND-AUTO-02"], ["IEC 60534", "GB/T 17213"], "调节阀Cv", ["fluid_type", "flow_m3_h", "pressure_drop_bar"], automation.valve_cv)
_reg("automation.control_loop", "automation", ["IND-AUTO"], ["GB 50093-2013"], "4-20mA回路", [], automation.control_loop)
_reg("automation.ups_battery", "automation", ["GB50300-07-06"], ["GB 50174"], "UPS与蓄电池", ["load_power_kW", "power_factor", "ups_capacity_kVA", "backup_hours"], automation.ups_battery)
_reg("automation.ddc_io", "automation", ["GB50300-07-04"], ["GB 50093-2013"], "DDC I/O裕量", ["ai_count", "ai_capacity"], automation.ddc_io)
# ---- C6–C10 新增 27 个 ----
_reg("safety.scaffold_bowl", "safety", ["WD-04", "WD-02"], ["JGJ 166-2016", "GB 55023-2022"], "碗扣式脚手架", ["tube_spec", "step_m", "longitudinal_spacing_m", "transverse_spacing_m", "horizontal_load_kN_per_m2", "axial_load_kN"], safety_scaffold.scaffold_bowl)
_reg("safety.scaffold_portal", "safety", ["WD-04"], ["JGJ 128-2019", "GB 55023-2022"], "门式钢管脚手架", ["tube_spec", "frame_height_m", "step_m", "longitudinal_spacing_m", "transverse_spacing_m", "height_m", "level_load_kN_per_m2"], safety_scaffold.scaffold_portal)
_reg("safety.climbing_scaffold", "safety", ["WD-04"], ["JGJ 202-2010", "GB 55023-2022"], "附着式升降脚手架", ["section_spec", "span_m", "chord_load_kN", "single_station_load_kN", "rated_capacity_kN", "through_bolt_spec", "wall_bolt_load_kN", "impact_load_kN", "fall_arrest_rated_kN"], safety_scaffold.climbing_scaffold)
_reg("safety.suspended_basket", "safety", ["WD-04"], ["GB/T 19155-2017"], "高处作业吊篮", ["section_spec", "front_beam_length_m", "counterweight_kg", "counterweight_centroid_m", "suspension_load_kN", "rope_diameter_mm", "hoist_rated_kN", "load_kN_per_m"], safety_scaffold.suspended_basket)
_reg("safety.unloading_platform", "safety", ["WD-04"], ["JGJ 80-2016", "GB 50017-2017"], "型钢卸料平台", ["section_spec", "cantilever_length_m", "anchor_length_m", "platform_load_kN_per_m2", "platform_width_m", "sub_beam_spacing_m", "sub_beam_load_kN_per_m", "rope_diameter_mm", "rope_angle_deg", "ring_diameter_mm", "ring_load_kN"], safety_scaffold.unloading_platform)
_reg("safety.formwork_beam", "safety", ["WD-02", "GB50300-02-01"], ["JGJ 162-2008"], "梁模板及支撑", ["pouring_speed_m_h", "temperature_C", "beam_width_m", "beam_height_m", "small_beam_spacing_m", "small_beam_spec", "tie_spec", "tie_spacing_m", "support_height_m", "axial_post_load_kN", "post_spec"], safety_formwork.formwork_beam)
_reg("safety.formwork_column", "safety", ["WD-02", "GB50300-02-01"], ["JGJ 162-2008"], "方柱模板体系", ["pouring_speed_m_h", "temperature_C", "pouring_height_m", "column_width_m", "column_height_m", "rib_spacing_m", "rib_spec", "hoop_spec", "hoop_spacing_m", "tie_spec"], safety_formwork.formwork_column)
_reg("safety.formwork_wall", "safety", ["WD-02", "GB50300-02-01"], ["JGJ 162-2008", "JGJ 386-2016"], "剪力墙模板体系", ["pouring_speed_m_h", "temperature_C", "pouring_height_m", "wall_height_m", "sub_rib_spacing_m", "sub_rib_spec", "main_rib_spec", "tie_spec", "tie_spacing_m", "prop_load_kN", "prop_spec", "prop_length_m"], safety_formwork.formwork_wall)
_reg("safety.basement_roof_reshore", "safety", ["WD-02"], ["GB 50010-2010", "JGJ 162-2008"], "地下室顶板回顶", ["vehicle_wheel_load_kN", "spread_length_m", "spread_width_m", "slab_thickness_mm", "slab_h0_mm", "slab_um_mm", "allowable_load_kPa", "post_spec", "post_single_load_kN"], safety_formwork.basement_roof_reshore)
_reg("safety.bailey_beam", "safety", ["WD-02", "GB50300-02-03"], ["GB 50017-2017"], "321型贝雷梁", ["arrangement", "span_m", "pin_diameter_mm", "pin_count"], safety_formwork.bailey_beam)
_reg("safety.slope_stability", "safety", ["WD-01", "GB50300-01-06"], ["JGJ 120-2012", "GB 50330-2013"], "基坑放坡稳定", ["slope_height_m", "slope_ratio_hv", "soil_unit_weight_kN_m3", "cohesion_kPa", "friction_deg"], safety_excavation.slope_stability)
_reg("safety.cantilever_pile", "safety", ["WD-01", "GB50300-01-03"], ["JGJ 120-2012"], "悬臂式排桩", ["excavation_depth_m", "embed_depth_m", "soil_unit_weight_kN_m3", "friction_deg", "pile_diameter_mm", "pile_spacing_m", "steel_area_mm2"], safety_excavation.cantilever_pile)
_reg("safety.soil_nail_wall", "safety", ["WD-01", "GB50300-01-03"], ["JGJ 120-2012"], "土钉墙支护", ["excavation_depth_m", "soil_unit_weight_kN_m3", "friction_deg", "cohesion_kPa", "nail_length_m", "nail_diameter_mm", "nail_spacing_h_m", "nail_spacing_v_m", "nail_bar_diameter_mm", "nail_tensile_design_kN", "nail_axial_force_kN", "shotcrete_thickness_mm"], safety_excavation.soil_nail_wall)
_reg("safety.gravity_retaining", "safety", ["WD-01", "GB50300-01-03"], ["JGJ 120-2012"], "重力式挡墙", ["wall_height_m", "wall_top_width_m", "wall_bottom_width_m", "soil_unit_weight_kN_m3", "friction_deg", "foundation_capacity_kPa"], safety_excavation.gravity_retaining)
_reg("safety.confined_water_heave", "safety", ["WD-01", "GB50300-01-04"], ["JGJ 120-2012"], "承压水抗突涌", ["confined_head_m", "soil_layers"], safety_excavation.confined_water_heave)
_reg("safety.tower_crane_pile", "safety", ["WD-03"], ["JGJ/T 187-2019", "JGJ 94-2008"], "塔吊桩基承台", ["pile_count", "pile_spacing_m", "cap_length_m", "cap_width_m", "cap_thickness_mm", "vertical_load_kN", "moment_kNm", "single_pile_comp_kN", "single_pile_uplift_kN"], safety_crane.tower_crane_pile)
_reg("safety.tower_crane_crossbeam", "safety", ["WD-03"], ["JGJ/T 187-2019"], "塔吊十字梁基础", ["beam_length_m", "beam_width_m", "base_depth_m", "vertical_load_kN", "moment_kNm", "soil_capacity_kPa"], safety_crane.tower_crane_crossbeam)
_reg("safety.tower_crane_attachment", "safety", ["WD-03"], ["JGJ/T 187-2019", "GB 5144-2006"], "塔吊附着装置", ["section_spec", "tower_height_m", "attachment_spacing_m", "max_unbalanced_moment_kNm", "bolt_diameter_mm", "embed_depth_mm", "edge_distance_mm"], safety_crane.tower_crane_attachment)
_reg("safety.hoist_foundation", "safety", ["WD-03"], ["JGJ 215-2010", "JGJ/T 187-2019"], "施工升降机基础", ["machine_weight_kN", "foundation_length_m", "foundation_width_m", "foundation_thickness_mm", "um_mm"], safety_crane.hoist_foundation)
_reg("safety.dual_crane_lift", "safety", ["WD-03"], ["JGJ 276-2012"], "双机抬吊与平衡梁", ["component_weight_kN", "cg_from_main_m", "cg_from_aux_m", "main_capacity_kN", "aux_capacity_kN", "beam_spec", "beam_span_m", "beam_load_kN_per_m"], safety_crane.dual_crane_lift)
_reg("safety.ground_anchor_winch", "safety", ["WD-03"], ["JGJ 276-2012"], "滑轮组卷扬机与地锚", ["lifted_weight_kN", "pulley_blocks", "rope_diameter_mm", "winch_rated_kN", "anchor_type", "anchor_burial_depth_m", "anchor_width_m", "soil_unit_weight_kN_m3", "friction_deg"], safety_crane.ground_anchor_winch)
_reg("safety.temp_water_supply", "safety", ["ORG-04", "GB50300-05-08"], ["GB 50720-2011", "GB 50013-2018"], "施工现场临时用水", ["construction_water_m3_d", "site_population", "living_area_population", "site_area_m2", "pipe_length_m"], safety_site.temp_water_supply)
_reg("safety.protection_shed", "safety", ["WD-04", "ORG-06"], ["JGJ 80-2016", "GB 50017-2017"], "安全防护棚", ["section_spec", "span_m", "dead_load_kN_per_m2", "live_load_kN_per_m2", "impact_load_kN", "spacing_m", "column_height_m", "foundation_capacity_kPa"], safety_site.protection_shed)
_reg("safety.temp_wall_wind", "safety", ["ORG-05", "WD-07"], ["GB 50009-2012", "GB 55034-2022"], "施工围墙抗风", ["wall_height_m", "wall_length_m", "basic_wind_pressure_kPa", "wall_weight_kN_per_m", "column_spec", "column_spacing_m", "foundation_capacity_kPa"], safety_site.temp_wall_wind)
_reg("safety.concrete_pumping", "safety", ["GB50300-02-01"], ["JGJ/T 10-2011"], "混凝土泵送阻力", ["horizontal_length_m", "flow_m3_h", "pressure_loss_per_100m_MPa", "pump_rated_pressure_MPa", "pipe_diameter_mm", "support_spacing_m"], safety_site.concrete_pumping)
_reg("safety.blasting_safety", "safety", ["WD-07"], ["GB 6722-2014"], "控制爆破安全距离", ["charge_per_delay_kg", "K_factor", "v_allow_mm_s", "actual_distance_m", "protected_distance_m"], safety_site.blasting_safety)
_reg("safety.hazardous_classifier", "safety", ["WD-01", "WD-02", "WD-03", "WD-04", "WD-05", "WD-06", "WD-07"], ["建办质〔2018〕31号", "住建部令第37号"], "危大/超危大判定", ["category"], safety_site.hazardous_classifier)
# ---- C11–C14 新增 26 个 ----
_reg("structural.rc_beam_flexure_shear", "structural", ["GB50300-02-01", "GB50300-02"], ["GB 50010"], "混凝土矩形梁受弯与受剪", ["width_mm", "height_mm", "moment_kNm", "shear_kN"], structural_rc.rc_beam_flexure_shear)
_reg("structural.rc_column_eccentric", "structural", ["GB50300-02-01"], ["GB 50010", "GB 50011"], "混凝土矩形偏心受压柱", ["width_mm", "depth_mm", "axial_load_kN", "moment_kNm", "provided_As_mm2"], structural_rc.rc_column_eccentric)
_reg("structural.rc_crack_deflection", "structural", ["GB50300-02-01"], ["GB 50010"], "混凝土裂缝与挠度", ["width_mm", "height_mm", "provided_As_mm2", "moment_quasi_kNm", "span_m"], structural_rc.rc_crack_deflection)
_reg("structural.rc_punching_shear", "structural", ["GB50300-02-01"], ["GB 50010"], "板柱节点冲切", ["slab_thickness_mm", "column_width_mm", "column_depth_mm", "punching_load_kN"], structural_rc.rc_punching_shear)
_reg("structural.masonry_bearing", "structural", ["GB50300-02-02"], ["GB 50003-2011"], "砌体受压局压高厚比", ["effective_height_m", "wall_thickness_mm", "wall_length_mm", "masonry_strength_MPa", "axial_load_kN", "bearing_length_mm", "bearing_width_mm", "local_load_kN"], structural_rc.masonry_bearing)
_reg("structural.shallow_foundation", "structural", ["GB50300-01"], ["GB 50007-2011"], "浅基础与软弱下卧层", ["fak_kPa", "foundation_width_m", "foundation_length_m", "depth_m", "gamma_above_kN_m3", "vertical_load_kN", "weak_fakz_kPa", "weak_layer_depth_m"], structural_rc.shallow_foundation)
_reg("structural.seismic_base_shear", "structural", ["GB50300-02"], ["GB 50011-2010"], "底部剪力法与剪重比", ["intensity_deg", "design_group", "site_class", "period_s", "structural_weight_kN"], structural_rc.seismic_base_shear)
_reg("structural.rebar_anchorage_lap", "structural", ["GB50300-02"], ["22G101-1", "GB 50010"], "钢筋锚固与搭接", ["bar_diameter_mm", "rebar_grade", "concrete_grade"], structural_tssd.rebar_anchorage_lap)
_reg("structural.rebar_substitution", "structural", ["GB50300-02"], ["GB 50010"], "钢筋代换校核", ["diameter1_mm", "count1", "diameter2_mm", "count2"], structural_tssd.rebar_substitution)
_reg("structural.two_way_slab", "structural", ["GB50300-02-01"], ["GB 50010"], "双向板弯矩与配筋", ["short_span_m", "long_span_m", "slab_thickness_mm", "uniform_load_kN_m2"], structural_tssd.two_way_slab)
_reg("structural.lintel_canopy", "structural", ["GB50300-02-02", "GB50300-02-01"], ["GB 50003", "GB 50010"], "过梁与悬挑雨篷", ["mode"], structural_tssd.lintel_canopy)
_reg("structural.stair_slab", "structural", ["GB50300-02-01"], ["GB 50010"], "板式楼梯斜板", ["flight_horizontal_m", "slab_thickness_mm"], structural_tssd.stair_slab)
_reg("structural.high_strength_bolt", "structural", ["GB50300-02-03"], ["GB 50017-2017"], "高强螺栓群连接", ["bolt_diameter_mm", "shear_per_bolt_kN"], structural_tssd.high_strength_bolt)
_reg("structural.steel_purlin", "structural", ["GB50300-02-03"], ["GB 50018", "GB 50017"], "冷弯薄壁檩条", ["section_spec", "span_m", "spacing_m", "roof_angle_deg"], structural_tssd.steel_purlin)
_reg("arch.stair_geometry", "architectural", ["GB50300-03"], ["GB 50352-2019"], "楼梯几何与净空", ["rise_mm", "tread_mm", "flight_width_m"], tangent_arch_hvac.stair_geometry)
_reg("arch.egress_daylighting", "architectural", ["GB50300-03"], ["GB 50016", "GB 50352"], "疏散与窗地比", ["occupant_count", "provided_exit_width_m"], tangent_arch_hvac.egress_daylighting)
_reg("arch.envelope_u_value", "architectural", ["GB50300-09"], ["GB 55015-2021"], "围护传热与热惰性", ["layers"], tangent_arch_hvac.envelope_u_value)
_reg("hvac.psychrometrics", "hvac", ["GB50300-08"], ["GB 50736-2012"], "湿空气状态参数", ["dry_bulb_C", "rh_percent"], tangent_arch_hvac.psychrometrics)
_reg("hvac.smoke_control", "hvac", ["GB50300-08"], ["GB 51251-2017"], "防排烟风量", ["door_area_m2", "door_count"], tangent_arch_hvac.smoke_control)
_reg("hvac.radiator_floor_heating", "hvac", ["GB50300-05", "GB50300-08"], ["GB 50736-2012", "JGJ 142"], "散热器与地暖", ["mode", "room_load_kW"], tangent_arch_hvac.radiator_floor_heating)
_reg("plumbing.stormwater_runoff", "plumbing", ["GB50300-05"], ["GB 50014-2021"], "室外雨水与管渠水力", ["A1", "return_period_years", "rain_duration_min", "runoff_coeff", "catchment_ha", "pipe_diameter_mm", "slope_percent"], tangent_plumb_elec.stormwater_runoff)
_reg("plumbing.roof_rainwater", "plumbing", ["GB50300-05", "GB50300-04"], ["GB 50015-2019"], "屋面雨水斗与立管", ["roof_area_m2", "rainfall_intensity_mm_min", "hopper_count", "riser_count"], tangent_plumb_elec.roof_rainwater)
_reg("plumbing.septic_grease_tank", "plumbing", ["GB50300-05"], ["GB 50015-2019"], "化粪池与隔油池", ["mode"], tangent_plumb_elec.septic_grease_tank)
_reg("plumbing.hot_water_demand", "plumbing", ["GB50300-05"], ["GB 50015-2019"], "生活热水耗热量", ["user_count", "cold_temp_C", "hot_temp_C"], tangent_plumb_elec.hot_water_demand)
_reg("electrical.lightning_risk", "electrical", ["GB50300-06"], ["GB 50057-2010"], "年预计雷击与防雷类别", ["length_m", "width_m", "height_m", "thunder_days_per_year"], tangent_plumb_elec.lightning_risk)
_reg("electrical.reactive_short_circuit", "electrical", ["GB50300-06"], ["GB 50054-2011"], "无功补偿与短路校验", ["active_power_kW", "pf_before", "pf_after"], tangent_plumb_elec.reactive_short_circuit)
# ---- C15 新增 7 个（22G101 平法钢筋算量与定尺下料）----
_reg("rebar.column_takeoff", "structural", ["GB50300-02"], ["22G101-1", "GB 50010", "GB/T 1499.2"], "框架柱平法钢筋算量", ["column_width_mm", "column_depth_mm", "clear_height_mm", "longitudinal_diameter_mm", "stirrup_diameter_mm", "stirrup_spacing_dense_mm", "stirrup_spacing_sparse_mm"], rebar_takeoff.column_takeoff)
_reg("rebar.beam_takeoff", "structural", ["GB50300-02"], ["22G101-1", "GB 50010", "GB/T 1499.2"], "框架梁平法钢筋算量", ["beam_width_mm", "beam_height_mm", "net_span_mm", "support_width_mm", "top_diameter_mm", "bottom_diameter_mm", "stirrup_diameter_mm", "stirrup_spacing_dense_mm", "stirrup_spacing_sparse_mm"], rebar_takeoff.beam_takeoff)
_reg("rebar.slab_takeoff", "structural", ["GB50300-02"], ["22G101-1", "GB 50010", "GB/T 1499.2"], "现浇楼板平法钢筋算量", ["slab_length_mm", "slab_width_mm", "slab_thickness_mm", "spacing_x_mm", "spacing_y_mm", "bottom_diameter_mm"], rebar_takeoff.slab_takeoff)
_reg("rebar.shear_wall_takeoff", "structural", ["GB50300-02"], ["22G101-1", "GB 50010", "GB/T 1499.2"], "剪力墙平法钢筋算量", ["wall_length_mm", "wall_height_mm", "wall_thickness_mm", "vertical_diameter_mm", "vertical_spacing_mm", "horizontal_diameter_mm", "horizontal_spacing_mm", "tie_diameter_mm", "tie_spacing_mm"], rebar_takeoff.shear_wall_takeoff)
_reg("rebar.foundation_takeoff", "structural", ["GB50300-01", "GB50300-02"], ["22G101-3", "GB 50010", "GB/T 1499.2"], "独立基础/承台/筏板平法钢筋算量", ["foundation_length_mm", "foundation_width_mm", "thickness_mm", "bottom_x_diameter_mm", "bottom_x_spacing_mm", "bottom_y_diameter_mm", "bottom_y_spacing_mm"], rebar_takeoff.foundation_takeoff)
_reg("rebar.stair_takeoff", "structural", ["GB50300-02"], ["22G101-2", "GB 50010", "GB/T 1499.2"], "板式楼梯平法钢筋算量", ["horizontal_net_span_mm", "flight_rise_mm", "flight_width_mm", "slab_thickness_mm", "bottom_diameter_mm", "bottom_spacing_mm", "top_diameter_mm", "top_spacing_mm", "dist_diameter_mm", "dist_spacing_mm"], rebar_takeoff.stair_takeoff)
_reg("rebar.cutting_stock", "structural", ["GB50300-02"], ["GB/T 1499.2", "GB 50010"], "钢筋定尺优化下料排样", ["demands", "diameter_mm"], rebar_takeoff.cutting_stock)
# ---- C16 高层建筑与核心筒/剪力墙 6 个 ----
_reg("structural.core_wall_axial_edge", "structural", ["GB50300-02-01", "GB50300-02"], ["JGJ 3-2010", "GB 55008-2021"], "核心筒/剪力墙轴压比与边缘构件判定", ["concrete_grade", "seismic_grade", "wall_length_mm", "wall_thickness_mm", "axial_load_kN"], structural_highrise.core_wall_axial_edge)
_reg("structural.shear_wall_section", "structural", ["GB50300-02-01", "GB50300-02"], ["JGJ 3-2010"], "剪力墙偏心受压正截面与斜截面受剪", ["concrete_grade", "wall_length_mm", "wall_thickness_mm", "axial_load_kN", "moment_kNm", "shear_kN", "story_height_mm", "vertical_As_mm2"], structural_highrise.shear_wall_section)
_reg("structural.coupling_beam", "structural", ["GB50300-02-01", "GB50300-02"], ["JGJ 3-2010"], "连梁跨高比与交叉暗撑判定", ["concrete_grade", "net_span_mm", "height_mm", "width_mm", "shear_kN"], structural_highrise.coupling_beam)
_reg("structural.highrise_stability_drift", "structural", ["GB50300-02-01", "GB50300-02"], ["JGJ 3-2010"], "高层高宽比、刚重比与层间位移角", ["building_height_m", "base_width_m", "story_count", "effective_stiffness_EJd_MN_m2", "total_gravity_kN", "system_type"], structural_highrise.highrise_stability_drift)
_reg("structural.load_combination", "structural", ["GB50300-02-01", "GB50300-02"], ["GB 55001-2021", "GB 55002-2021"], "GB 55001 荷载组合合成器", ["dead_load_kN", "live_load_kN", "wind_load_kN", "earthquake_load_kN"], structural_highrise.load_combination)
_reg("structural.highrise_wind_load", "structural", ["GB50300-02-01", "GB50300-02"], ["GB 50009-2012", "GB 55001-2021"], "高层风荷载与基底倾覆弯矩", ["basic_wind_pressure_kPa", "terrain_category", "height_m", "shape_coefficient", "building_width_m"], structural_highrise.highrise_wind_load)
# ---- C17 钢结构全系列 6 个 ----
_reg("structural.steel_beam_stability", "structural", ["GB50300-02-03", "GB50300-02"], ["GB 50017-2017"], "钢梁整体弯扭屈曲稳定与腹板局部稳定", ["section_spec", "steel_grade", "moment_kNm", "unsupported_length_m"], structural_steel_adv.steel_beam_stability)
_reg("structural.steel_plate_compactness", "structural", ["GB50300-02-03", "GB50300-02"], ["GB 50017-2017"], "截面板件宽厚比等级 S1–S5 判别", ["section_spec", "steel_grade", "required_class"], structural_steel_adv.steel_plate_compactness)
_reg("structural.steel_panel_zone", "structural", ["GB50300-02-03", "GB50300-02"], ["GB 50017-2017"], "钢框架刚性梁柱节点域抗剪承载力", ["left_beam_moment_kNm", "right_beam_moment_kNm", "beam_depth_mm", "column_shear_kN", "column_depth_mm", "web_thickness_mm"], structural_steel_adv.steel_panel_zone)
_reg("structural.steel_column_base", "structural", ["GB50300-02-03", "GB50300-02"], ["GB 50017-2017"], "外露式/埋入式钢柱脚设计校核", ["base_type", "axial_load_kN", "moment_kNm", "shear_kN", "base_plate_length_mm", "base_plate_width_mm", "plate_thickness_mm", "column_depth_mm", "anchor_bolt_diameter_mm", "concrete_fc_MPa"], structural_steel_adv.steel_column_base)
_reg("structural.space_truss_ball_joint", "structural", ["GB50300-02-03", "GB50300-02"], ["JGJ 7-2010"], "空间网架杆件稳定与球节点承载力", ["section_spec", "member_force_kN", "member_type", "effective_length_m", "joint_type", "ball_diameter_mm", "ball_thickness_mm"], structural_steel_adv.space_truss_ball_joint)
_reg("structural.portal_frame_rafter", "structural", ["GB50300-02-03", "GB50300-02"], ["GB 51022-2015"], "门式刚架斜梁与摇摆柱校核", ["section_spec", "rafter_moment_kNm", "rafter_shear_kN", "out_of_plane_length_m", "column_axial_kN", "column_length_m", "span_m"], structural_steel_adv.portal_frame_rafter)
# ---- C18 组合结构/预应力/群桩/隔震 6 个 ----
_reg("structural.cfst_column", "structural", ["GB50300-02-04", "GB50300-02"], ["GB 50936-2014"], "钢管混凝土柱套箍系数与轴压承载力", ["concrete_grade", "outer_diameter_mm", "wall_thickness_mm", "column_length_m", "axial_load_kN"], structural_composite_iso.cfst_column)
_reg("structural.src_column", "structural", ["GB50300-02-05", "GB50300-02"], ["JGJ 138-2016"], "型钢混凝土 SRC 柱含钢率与承载力", ["steel_section_spec", "concrete_grade", "column_width_mm", "column_depth_mm", "axial_load_kN", "moment_kNm"], structural_composite_iso.src_column)
_reg("structural.composite_beam_stud", "structural", ["GB50300-02", "GB50300-02-03"], ["JGJ 138-2016"], "组合梁/组合楼板栓钉抗剪连接", ["concrete_grade", "stud_diameter_mm", "beam_steel_area_mm2", "concrete_slab_thickness_mm", "effective_width_mm", "shear_span_length_m", "stud_tensile_strength_MPa"], structural_composite_iso.composite_beam_stud)
_reg("structural.prestressed_beam", "structural", ["GB50300-02-01", "GB50300-02"], ["GB 50010"], "预应力混凝土梁损失、抗裂与承载力", ["concrete_grade", "width_mm", "height_mm", "strand_area_mm2", "sigma_con_MPa", "moment_design_kNm"], structural_composite_iso.prestressed_beam)
_reg("structural.pile_group_settlement", "structural", ["GB50300-01", "GB50300-02"], ["JGJ 94-2008"], "群桩复合基桩承载力与沉降估算", ["pile_diameter_mm", "pile_count", "pile_length_m", "layers", "tip_resistance_kPa", "vertical_load_kN", "cap_thickness_mm", "cap_width_m", "cap_length_m", "punching_load_kN"], structural_composite_iso.pile_group_settlement)
_reg("structural.seismic_isolation_bearing", "structural", ["GB50300-02-01", "GB50300-02"], ["GB/T 51408-2021"], "隔震橡胶支座面压、拉应力与剪应变", ["building_class", "bearing_area_mm2", "vertical_load_kN", "horizontal_displacement_mm", "rubber_thickness_mm"], structural_composite_iso.seismic_isolation_bearing)
# ---- C19 新增 10 个（消防/机电抗震/洁净/压力管道/燃气/加固/检测/声学）----
_reg("fire.sprinkler_hydraulics", "fire", ["GB50300-05", "GB50300-05-08"], ["GB 50084", "GB 55036-2022"], "自动喷水灭火作用面积流量与末端试水", ["hazard_level", "design_area_m2", "spray_density_L_min_m2", "provided_flow_L_s", "most_remote_pressure_MPa"], specialty_ext.sprinkler_hydraulics)
_reg("fire.extinguisher_config", "fire", ["GB50300-05", "GB50300-05-08"], ["GB 50140"], "建筑灭火器配置级别与保护距离", ["hazard_level", "protected_area_m2", "extinguisher_rating_A", "provided_count", "provided_max_distance_m"], specialty_ext.extinguisher_config)
_reg("fire.gas_suppression", "fire", ["GB50300-05", "GB50300-05-08"], ["GB 50370"], "气体灭火设计用量与泄压口面积", ["agent", "net_volume_m3", "cylinder_capacity_kg", "provided_cylinders", "provided_vent_area_m2"], specialty_ext.gas_suppression)
_reg("mep.seismic_bracing", "mep", ["GB50300-08", "GB50300-05", "GB50300-06"], ["GB 50981"], "机电抗震支吊架地震作用与锚栓校核", ["gravity_load_kN", "alpha_max", "brace_count", "brace_capacity_kN", "anchor_shear_capacity_kN", "anchor_tensile_capacity_kN"], specialty_ext.seismic_bracing)
_reg("hvac.cleanroom_airflow", "hvac", ["GB50300-08", "GB50300-08-05"], ["GB 50073", "GB 50591"], "洁净室换气次数送风量与正压差", ["iso_class", "room_area_m2", "room_height_m", "provided_supply_airflow_m3_h", "positive_pressure_Pa", "provided_hepa_count"], specialty_ext.cleanroom_airflow)
_reg("power.industrial_pipe_wall", "power", ["IND-POWER-01"], ["GB 50316", "GB/T 20801"], "工业金属压力管道壁厚与水压试验", ["design_pressure_MPa", "outer_diameter_mm", "allowable_stress_MPa", "nominal_wall_mm", "provided_hydrotest_pressure_MPa"], specialty_ext.industrial_pipe_wall)
_reg("power.gas_pipe_hydraulics", "power", ["IND-POWER-01"], ["GB 50028", "GB 55009-2021"], "燃气管道沿程压降与流速校核", ["flow_m3_h", "pipe_inner_diameter_mm", "pipe_length_m", "allowable_pressure_drop_kPa"], specialty_ext.gas_pipe_hydraulics)
_reg("structural.rc_strengthening_cfrp", "structural", ["GB50300-02-01", "GB50300-02"], ["GB 50367", "GB 55021-2021"], "混凝土梁粘贴 CFRP 受弯加固与剥离控制", ["beam_width_mm", "beam_height_mm", "existing_capacity_kNm", "cfrp_area_mm2", "cfrp_strength_MPa", "moment_demand_kNm"], specialty_ext.rc_strengthening_cfrp)
_reg("inspection.rebound_strength", "inspection", ["GB50300-02-01"], ["JGJ/T 23"], "回弹法混凝土抗压强度推定", ["rebound_values", "required_strength_MPa"], specialty_ext.rebound_strength)
_reg("arch.acoustics_reverberation", "architectural", ["GB50300-03"], ["GB 50118", "GB 55016-2021"], "室内混响时间与分户隔声量校核", ["room_volume_m3", "total_surface_m2", "avg_absorption_coeff", "target_T60_s", "provided_partition_Rw_dB", "required_partition_Rw_dB"], specialty_ext.acoustics_reverberation)
# ---- C20 新增 12 个（幕墙/装配式/市政顶管/海绵/新能源/人防/动力基础）----
_reg("curtainwall.glass_silicone", "curtainwall", ["GB50300-03-07"], ["JGJ 102", "GB/T 21086"], "玻璃幕墙强度挠度与硅酮结构胶宽", ["panel_width_m", "panel_height_m", "glass_thickness_mm", "wind_load_kPa", "glass_strength_MPa", "provided_glue_width_mm", "glue_load_kN"], specialty_civil_ext.glass_silicone)
_reg("curtainwall.mullion_anchor", "curtainwall", ["GB50300-03-07"], ["JGJ 102", "JGJ 133"], "幕墙立柱横梁强度挠度与预埋件锚筋", ["span_m", "line_load_kN_m", "section_W_mm3", "section_I_mm4", "material_f_MPa", "anchor_tensile_demand_kN", "anchor_shear_demand_kN", "anchor_tensile_capacity_kN", "anchor_shear_capacity_kN"], specialty_civil_ext.mullion_anchor)
_reg("prefab.pc_lifting", "prefab", ["GB50300-02-01", "GB50300-02"], ["JGJ 1", "GB/T 51231"], "装配式预制构件脱模吸附与吊索校核", ["component_weight_kN", "contact_area_m2", "sling_legs", "sling_angle_deg", "sling_capacity_kN", "lifting_limit_kN"], specialty_civil_ext.pc_lifting)
_reg("prefab.wall_brace_slab", "prefab", ["GB50300-02-01"], ["JGJ 1"], "预制墙板斜支撑稳定与叠合板挠度", ["wall_height_m", "wall_weight_kN", "wind_pressure_kPa", "brace_count", "brace_capacity_kN", "brace_length_m", "brace_section_f_MPa", "slab_span_m", "slab_load_kN_m2"], specialty_civil_ext.wall_brace_slab)
_reg("municipal.buried_pipe_load", "municipal", ["IND-POWER-01"], ["GB 50332"], "埋地管道覆土荷载与环刚度变形", ["outer_diameter_m", "cover_depth_m", "soil_unit_weight_kN_m3", "live_load_kPa", "ring_stiffness_kN_m2"], specialty_civil_ext.buried_pipe_load)
_reg("municipal.pipe_jacking", "municipal", ["IND-POWER-01"], ["GB 50332", "GB 50268"], "顶管总顶力与后背墙抗滑移稳定", ["pipe_outer_diameter_m", "jacking_length_m", "friction_kPa", "provided_jacking_force_kN", "reaction_wall_depth_m", "soil_unit_weight_kN_m3", "reaction_width_m"], specialty_civil_ext.pipe_jacking)
_reg("municipal.road_subgrade", "municipal", ["GB50300-05"], ["CJJ 1"], "市政道路轴载换算与路基基层校核", ["axle_load_kN", "repetitions", "estimated_deflection_mm", "base_tensile_strength_kPa", "base_tensile_stress_kPa"], specialty_civil_ext.road_subgrade)
_reg("energy.rooftop_pv_bracket", "energy", ["GB50300-04"], ["GB 50797", "GB 50009"], "屋面光伏支架荷载组合与风吸力抗拔", ["wind_pressure_kPa", "snow_load_kPa", "dead_load_kPa", "live_load_kPa", "roof_reserve_kPa", "panel_area_m2", "bracket_dead_load_kN"], specialty_civil_ext.rooftop_pv_bracket)
_reg("energy.ev_charging_load", "energy", ["GB50300-06"], ["GB 50966", "GB 51348"], "电动汽车充电桩负荷与变压器扩容", ["installed_power_kW", "demand_factor", "power_factor", "transformer_capacity_kVA"], specialty_civil_ext.ev_charging_load)
_reg("municipal.sponge_runoff", "municipal", ["GB50300-05"], ["GB 50400", "GB/T 51345"], "海绵城市年径流调蓄池容积校核", ["annual_runoff_control_ratio", "design_rainfall_mm_H", "catchment_area_ha", "runoff_coeff_psi", "provided_tank_volume_m3"], specialty_civil_ext.sponge_runoff)
_reg("civil_defense.ventilation", "civil_defense", ["GB50300-01"], ["GB 50038"], "人防战时通风量与过滤吸收器校核", ["mode", "occupant_count", "provided_airflow_m3_h"], specialty_civil_ext.civil_defense_ventilation)
_reg("industrial.machine_foundation", "industrial", ["IND-POWER"], ["GB 50040"], "动力机器基础质量比与避振频率比", ["machine_weight_kN", "foundation_weight_kN", "soil_capacity_kPa", "base_area_m2", "natural_frequency_Hz", "excitation_frequency_Hz", "allowable_vibration_velocity_mm_s", "estimated_velocity_mm_s"], specialty_civil_ext.machine_foundation)
# ---- S86–S95 集成 3 项 + 子领域动态登记（模块缺失时跳过，不影响既有项）----
for _pit in pit_integration.PIT_CALCS:
    _reg(*_pit)
for _mod_name in ("pit_support", "pit_ground", "pit_water"):
    _full = f"tenderblueprint.engineering.calc.{_mod_name}"
    try:
        _pit_mod = importlib.import_module(_full)
    except ModuleNotFoundError as exc:
        if exc.name == _full:
            REGISTRY_UNAVAILABLE[_mod_name] = f"module_not_found:{exc}"
            continue
        raise
    if not hasattr(_pit_mod, "PIT_CALCS"):
        raise EngineeringCalcError("invalid_registration", f"{_mod_name} 缺少 PIT_CALCS 契约")
    for _pit in _pit_mod.PIT_CALCS:
        _reg(*_pit)


def list_calculators(discipline: str | None = None, gb_code: str | None = None) -> list[dict]:
    out = []
    for e in _REGISTRY.values():
        if discipline is not None and e["discipline"] != discipline:
            continue
        if gb_code is not None and gb_code not in e["gb_codes"]:
            continue
        out.append(copy.deepcopy({k: v for k, v in e.items() if k != "_func"}))
    return sorted(out, key=lambda x: x["calc_id"])


def _require_calc_id(calc_id) -> str:
    if not isinstance(calc_id, str) or not calc_id.strip():
        raise EngineeringCalcError("invalid_calc_id", "calc_id 必须为非空字符串")
    cid = calc_id.strip()
    if cid not in _REGISTRY:
        raise EngineeringCalcError("unknown_calc", f"未知计算器: {calc_id}", {"calc_id": calc_id})
    return cid


def get_calculator(calc_id: str) -> dict:
    cid = _require_calc_id(calc_id)
    return copy.deepcopy({k: v for k, v in _REGISTRY[cid].items() if k != "_func"})


def run_calculation(calc_id: str, params: dict):
    cid = _require_calc_id(calc_id)
    if not isinstance(params, dict):
        raise EngineeringCalcError("invalid_params", "params 必须为对象")
    try:
        p = copy.deepcopy(params)
    except Exception as exc:
        raise EngineeringCalcError("invalid_params", "params 无法安全复制", {"calc_id": cid}) from exc
    try:
        return _REGISTRY[cid]["_func"](p)
    except EngineeringCalcError:
        raise
    except OverflowError as exc:
        raise EngineeringCalcError("numeric_overflow", f"数值溢出: {exc}", {"calc_id": cid}) from exc
    except (KeyError, ValueError, ZeroDivisionError, TypeError) as exc:
        raise EngineeringCalcError("material_or_value_error", f"材料库/数值错误: {exc}", {"calc_id": cid, "error_type": type(exc).__name__}) from exc


def run_calculation_batch(items) -> list:
    """批量计算：items=[{calc_id, params}]；容器/行畸形显式拒绝，非列表不静默当空。"""
    if not isinstance(items, list):
        raise EngineeringCalcError("invalid_batch", "批量参数必须为数组")
    out = []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            out.append({"calc_id": None, "ok": False, "code": "invalid_item", "message": f"批量项[{i}]必须为对象"})
            continue
        cid = it.get("calc_id")
        raw_params = it.get("params", {})
        if not isinstance(raw_params, dict):
            out.append({"calc_id": cid, "ok": False, "code": "invalid_params", "message": f"批量项[{i}].params 必须为对象"})
            continue
        else:
            params = raw_params
        try:
            r = run_calculation(cid, params)
            out.append(r.to_dict() if hasattr(r, "to_dict") else r)
        except EngineeringCalcError as exc:
            out.append({"calc_id": cid, "ok": False, "code": exc.code, "message": str(exc), "details": exc.details})
        except Exception as exc:
            out.append({"calc_id": cid, "ok": False, "code": "calc_failed", "message": str(exc)})
    return out


__all__ = ["list_calculators", "get_calculator", "run_calculation", "run_calculation_batch", "REGISTRY_UNAVAILABLE"]
