"""自动化与智能化工程计算（C3-7，IEC 60534 / GB 50093 / GB 50174）。"""
from __future__ import annotations

import math

from .base import CalcResult, EngineeringCalcError, CheckItem, check_ge, check_le, non_negative, opt_finite, positive, ranged, reject_unknown


def valve_cv(params: dict) -> CalcResult:
    reject_unknown(params, {"fluid_type", "flow_m3_h", "density_kg_m3", "pressure_drop_bar", "inlet_pressure_bar", "selected_cv", "valve_authority", "gas_specific_gravity", "absolute_inlet_pressure_bar", "temperature_C"})
    ft = params.get("fluid_type", "liquid")
    if ft not in ("liquid", "gas"):
        raise EngineeringCalcError("param_out_of_range", "fluid_type 须为 liquid/gas")
    Q = positive(params, "flow_m3_h")
    rho = positive(params, "density_kg_m3") if "density_kg_m3" in params else 1000.0
    dP = positive(params, "pressure_drop_bar")
    Cv_sel = positive(params, "selected_cv") if "selected_cv" in params else 0.0
    auth = ranged(params, "valve_authority", 0.01, 1.0) if "valve_authority" in params else 0.3
    if ft == "liquid":
        # IEC 60534：Kv = Q*sqrt(SG/dP)，Cv = 1.156*Kv（原误以 Cv 为公制值低估 13.5%）
        Kv_req = Q * math.sqrt((rho / 1000.0) / dP)
        Cv_req = Kv_req * 1.156
    else:
        P1 = positive(params, "absolute_inlet_pressure_bar") if "absolute_inlet_pressure_bar" in params else 2.0
        if dP >= P1:
            raise EngineeringCalcError("param_out_of_range", "气体工况 dP 须小于入口绝压 P1（阻塞流须按 IEC 60534 另式）")
        sg = positive(params, "gas_specific_gravity") if "gas_specific_gravity" in params else 1.0
        Twork = ranged(params, "temperature_C", -50, 300) if "temperature_C" in params else 20.0
        # 气体简化式含温度修正 sqrt((Twork+273)/293)
        Kv_req = Q / 31.6 * math.sqrt(sg / dP * (1 + 0.5 * dP / P1) * (Twork + 273.0) / 293.0)
        Cv_req = Kv_req * 1.156
    ratio = Cv_sel / Cv_req if Cv_req and Cv_sel else 0
    checks = []
    if Cv_sel > 0:
        checks.append(check_le("选型Cv/需求Cv上限比", ratio, 1.6, "-"))
        checks.append(check_ge("选型Cv/需求Cv下限比", ratio, 1.0, "-"))
    checks.append(check_ge("阀权度", auth, 0.3, "-"))
    checks.append(check_ge("流量裕量(m3/h)", Q, 0.0, "m3/h"))
    return CalcResult("automation.valve_cv", "automation", "调节阀流通能力Cv/Kv校核",
        ["IEC 60534", "GB/T 17213"],
        [f"{ft} 介质：Kv=Q·√(SG/ΔP)，Cv=1.156·Kv；气体含温度修正且要求 ΔP<P1。阀权度≥0.3。正式按 IEC 60534-2-1 复核（含闪蒸/空化/阻塞流）。"],
        dict(params), {"Cv_required": Cv_req, "Kv_required": Kv_req, "Cv_ratio": ratio}, checks)


def control_loop(params: dict) -> CalcResult:
    reject_unknown(params, {"loop_resistance_ohm", "cable_length_m", "cable_resistance_ohm_km", "supply_voltage_V", "min_device_voltage_V", "loop_current_A", "panel_total_power_W", "panel_supply_capacity_W"})
    Rloop = positive(params, "loop_resistance_ohm") if "loop_resistance_ohm" in params else 250.0
    L = positive(params, "cable_length_m") if "cable_length_m" in params else 100.0
    Rkm = positive(params, "cable_resistance_ohm_km") if "cable_resistance_ohm_km" in params else 30.0
    Us = opt_finite(params, "supply_voltage_V", 24.0)
    Umin = opt_finite(params, "min_device_voltage_V", 18.0)
    Iloop = opt_finite(params, "loop_current_A", 0.02)
    Ppanel = positive(params, "panel_total_power_W") if "panel_total_power_W" in params else 200.0
    Pcap = positive(params, "panel_supply_capacity_W") if "panel_supply_capacity_W" in params else 480.0
    if Us <= 0 or Umin < 0 or Iloop < 0:
        raise EngineeringCalcError("param_out_of_range", "供电/最低电压/回路电流组合不合理")
    # 双线往返线阻 + 负载电阻压降均计入端电压（原漏 ×2 且漏扣负载）
    Rcable = 2.0 * Rkm * L / 1000.0
    Rtot = Rloop + Rcable
    Udev = Us - Iloop * Rtot
    checks = [
        check_ge("仪表端电压(V)", Udev, Umin, "V"),
        check_le("盘柜总功率上限(W)", Ppanel, Pcap, "W"),
        check_le("回路总电阻(Ω)上限筛查", Rtot, 1200.0, "Ω"),
    ]
    return CalcResult("automation.control_loop", "automation", "4-20mA回路与盘柜电源校核",
        ["GB 50093-2013"],
        [f"Rcable=2·{Rkm}Ω/km·{L}m（往返）；Udev=Us−I·(Rloop+Rcable)={Udev:.2f}V（check_ge 防负电压除零崩溃）。"],
        dict(params), {"Rcable_ohm": Rcable, "Rtotal_ohm": Rtot, "Udevice_V": Udev}, checks)


def ups_battery(params: dict) -> CalcResult:
    reject_unknown(params, {"load_power_kW", "power_factor", "ups_capacity_kVA", "battery_voltage_V", "backup_hours", "discharge_factor", "battery_capacity_Ah"})
    P = positive(params, "load_power_kW")
    pf = ranged(params, "power_factor", 0.1, 1.0)
    cap = positive(params, "ups_capacity_kVA")
    tb = positive(params, "backup_hours")
    kdis = ranged(params, "discharge_factor", 0.1, 1.0) if "discharge_factor" in params else 0.8
    Ah_avail = positive(params, "battery_capacity_Ah") if "battery_capacity_Ah" in params else 0.0
    Sload = P / pf
    # 所需安时：Ah = P(kW)*1000*tb / (Vbat * kdis * 逆变效率0.9)
    Vbat = positive(params, "battery_voltage_V") if "battery_voltage_V" in params else 96.0
    Ah_req = P * 1000 * tb / (Vbat * kdis * 0.9)
    checks = [
        check_le("UPS视在功率(kVA)", Sload, cap, "kVA"),
        check_le("UPS加载率", Sload / cap, 0.8, "-"),
    ]
    if Ah_avail > 0:
        checks.append(check_ge("蓄电池容量(Ah)", Ah_avail, Ah_req, "Ah"))
    else:
        checks.append(check_ge("后备安时需求(Ah)", Ah_req, Ah_req, "Ah"))
    return CalcResult("automation.ups_battery", "automation", "UPS容量与蓄电池后备校核",
        ["GB 50174"],
        [f"S=P/pf={Sload:.1f}kVA；Ah=P·t/(V·k·η)，k放电={kdis}，逆变η=0.9；加载率上限 0.8 筛查。正式按电池放电曲线与温度复核。"],
        dict(params), {"S_load_kVA": Sload, "Ah_required": Ah_req}, checks)


def ddc_io(params: dict) -> CalcResult:
    reject_unknown(params, {"ai_count", "ao_count", "di_count", "do_count", "ai_capacity", "ao_capacity", "di_capacity", "do_capacity", "spare_percent"})
    spare = opt_finite(params, "spare_percent", 20.0)
    if spare < 0 or spare >= 100:
        raise EngineeringCalcError("param_out_of_range", "spare_percent 须在 [0,100)")
    def _cnt(name, capname):
        # 真正支持 0 点：non_negative 允许 0（缺省未给 = 0）
        v = non_negative(params, name) if name in params else 0.0
        c = non_negative(params, capname) if capname in params else 0.0
        return v, c
    ai, cai = _cnt("ai_count", "ai_capacity")
    ao, cao = _cnt("ao_count", "ao_capacity")
    di, cdi = _cnt("di_count", "di_capacity")
    do, cdo = _cnt("do_count", "do_capacity")
    checks = []
    for label, used, capv in (("AI", ai, cai), ("AO", ao, cao), ("DI", di, cdi), ("DO", do, cdo)):
        if capv > 0:
            checks.append(check_le(f"{label}点数裕量利用率", used / capv, 1 - spare / 100, "-"))
        elif used > 0:
            checks.append(CheckItem(f"{label}点数(无容量配置)", float(used), 0.0, "点", 999.0, False))
        elif used == 0 and capv == 0:
            continue  # 该类型未使用：0 点 0 容量不校核
    if not checks:
        raise EngineeringCalcError("missing_param", "ddc_io 至少须给出一种 I/O 的 count 与 capacity")
    total_used = ai + ao + di + do
    total_cap = cai + cao + cdi + cdo
    return CalcResult("automation.ddc_io", "automation", "BA/DDC点表与I/O裕量校核",
        ["GB 50093-2013"],
        [f"各类型按 (1-{spare}%) 上限校核裕量；未配置容量但有使用点数视为不通过。正式含备品备件与扩展槽复核。"],
        dict(params), {"total_used": total_used, "total_capacity": total_cap}, checks)
