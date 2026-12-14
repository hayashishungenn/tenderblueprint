"""工程计算注册表（C4-1）：33 个计算器统一注册与分发。"""
from __future__ import annotations

from . import automation, electrical, hvac, plumbing, power, safety, structural
from .base import EngineeringCalcError


def _entry(calc_id, discipline, gb_codes, refs, title, required, func):
    return {"calc_id": calc_id, "discipline": discipline, "gb_codes": list(gb_codes),
            "standard_refs": list(refs), "title": title, "required_params": list(required), "_func": func}


_REGISTRY: dict[str, dict] = {}


def _reg(calc_id, discipline, gb_codes, refs, title, required, func):
    _REGISTRY[calc_id] = _entry(calc_id, discipline, gb_codes, refs, title, required, func)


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


def list_calculators(discipline: str | None = None, gb_code: str | None = None) -> list[dict]:
    out = []
    for e in _REGISTRY.values():
        if discipline is not None and e["discipline"] != discipline:
            continue
        if gb_code is not None and gb_code not in e["gb_codes"]:
            continue
        out.append({k: v for k, v in e.items() if k != "_func"})
    return sorted(out, key=lambda x: x["calc_id"])


def get_calculator(calc_id: str) -> dict:
    if calc_id not in _REGISTRY:
        raise EngineeringCalcError("unknown_calc", f"未知计算器: {calc_id}", {"calc_id": calc_id})
    e = _REGISTRY[calc_id]
    return {k: v for k, v in e.items() if k != "_func"}


def run_calculation(calc_id: str, params: dict):
    if calc_id not in _REGISTRY:
        raise EngineeringCalcError("unknown_calc", f"未知计算器: {calc_id}", {"calc_id": calc_id})
    if not isinstance(params, dict):
        raise EngineeringCalcError("invalid_params", "params 必须为对象")
    try:
        return _REGISTRY[calc_id]["_func"](dict(params))
    except EngineeringCalcError:
        raise
    except (KeyError, ValueError, ZeroDivisionError) as exc:
        raise EngineeringCalcError("material_or_value_error", f"材料库/数值错误: {exc}") from exc


def run_calculation_batch(items) -> list:
    """批量计算：items=[{calc_id, params}]，单项失败以 error dict 回收行（不整体中断）。"""
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            out.append({"calc_id": None, "ok": False, "code": "invalid_item", "message": "批量项必须为对象"})
            continue
        cid = it.get("calc_id")
        try:
            r = run_calculation(cid, it.get("params") or {})
            out.append(r.to_dict() if hasattr(r, "to_dict") else r)
        except EngineeringCalcError as exc:
            out.append({"calc_id": cid, "ok": False, "code": exc.code, "message": str(exc)})
        except Exception as exc:
            out.append({"calc_id": cid, "ok": False, "code": "calc_failed", "message": str(exc)})
    return out


__all__ = ["list_calculators", "get_calculator", "run_calculation", "run_calculation_batch"]
