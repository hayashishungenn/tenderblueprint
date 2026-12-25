import math

from .registry import run_calculation
from .site_models import Sheet, Study, grid, require, values


VARIANTS = {
    "PM01-003": "structural.rc_beam_flexure_shear",
    "PM01-036": "climbing_scaffold", "PM01-037": "climbing_scaffold",
    "PM02-001": "hazardous_classifier",
    "PM01-012": "suspended_basket", "PM01-023": "cantilever_scaffold",
    "PM01-042": "unloading_platform", "PM01-053": "protection_shed",
    "PM02-012": "formwork_wall", "PM02-046": "formwork_column", "PM02-049": "formwork_wall",
    "PM05-002": "slope_stability", "PM05-004": "pit_ground_slope_circular",
    "PM05-005": "pit_ground_soil_nail_composite", "PM05-006": "pit_ground_cement_soil_wall",
    "PM05-007": "pit_ground_slope_planar", "PM05-008": "pit_ground_slope_foldline",
    "PM05-009": "pit_ground_rock_anchor_shotcrete", "PM05-010": "pit_ground_prestressed_anchor",
    "PM05-011": "pit_ground_manual_dug_pile", "PM06-001": "pit_water_sump_inflow",
    "PM06-002": "pit_water_curtain_seepage", "PM06-003": "pit_water_large_well_yield",
    "PM06-004": "pit_water_wellpoint_spacing",
}


def variant(cid, p):
    kind = VARIANTS[cid]
    if kind == "formwork_wall":
        require(p.get("aluminium_system", False) is (cid == "PM02-012"), "铝模选项与目录号冲突")
    wells = p.get("well_points_m") if cid == "PM06-003" else None
    args = p
    if cid == "PM06-003" and "well_points_m" in p:
        require(isinstance(wells, list), "well_points_m 须为坐标数组")
        args = {k: v for k, v in p.items() if k != "well_points_m"}
    result = run_calculation(kind if "." in kind else "safety."+kind, args)
    result.params = dict(p)
    r = result.results
    s = Sheet(result.title+" · 参数图")
    if kind == "hazardous_classifier":
        require(p["category"] == "formwork", "须为模板支撑类别")
        span, h = values(p, "formwork_span_m", "formwork_height_m")
        s.box("FRAME", span, h)
        s.notes = ["危大判别区段", f"等级 {r['level']}，命中 {len(r['hits'])} 项"]
    elif kind == "structural.rc_beam_flexure_shear":
        s.box("BEAM", p["width_mm"]/1000, p["height_mm"]/1000)
        s.notes = ["梁截面，钢筋布置待核"]
    elif kind == "climbing_scaffold":
        span, h = values(p, "span_m", "main_frame_calc_length_m")
        s.box("FRAME", span, h)
        s.line("STRUT", 0, 0, span, h)
        s.notes = ["单元计算简图，非实测搭设尺寸", f"机位计算跨度 {span:g} m"]
    elif kind == "suspended_basket":
        a, b = values(p, "front_beam_length_m", "rear_beam_length_m")
        s.line("BEAM", -b, 0, a, 0)
        s.line("POST", 0, 0, 0, -a/5)
        s.notes = [f"前臂 {a:g} m，后臂 {b:g} m", f"配重 {p['counterweight_kg']} kg"]
    elif kind in ("cantilever_scaffold", "unloading_platform"):
        a, b = values(p, "cantilever_length_m", "anchor_length_m")
        angle = math.radians(p["rope_angle_deg"])
        s.line("BEAM", -b, 0, a, 0)
        s.line("TIE", a, 0, 0, a*math.tan(angle))
        s.notes = [f"挑长 {a:g} m，锚长 {b:g} m", f"绳角 {p['rope_angle_deg']}°"]
    elif kind == "protection_shed":
        span, h = values(p, "span_m", "column_height_m")
        s.box("FRAME", span, h)
        s.notes = [f"柱高 {h:g} m", f"跨度 {span:g} m"]
    elif kind == "formwork_column":
        w, h, pitch = values(p, "column_width_m", "column_height_m", "hoop_spacing_m")
        s.box("FRAME", w, h)
        for z in grid(h, pitch)[1:-1]:
            s.line("TIE", 0, z, w, z)
        s.notes = [f"柱箍间距 {pitch:g} m", f"柱宽 {w:g} m"]
    elif kind == "formwork_wall":
        h, pitch, w = values(p, "wall_height_m", "sub_rib_spacing_m", "main_rib_span_m")
        s.box("FRAME", w, h)
        for x in grid(w, pitch)[1:-1]:
            s.line("POST", x, 0, x, h)
        s.notes = [f"次楞间距 {pitch:g} m", f"主楞跨度 {w:g} m", f"对拉间距 {p['tie_spacing_m']} m"]
    elif cid in ("PM05-002", "PM05-007"):
        h, ratio = values(p, "slope_height_m", "slope_ratio_hv")
        s.line("GROUND", 0, -h, -h*ratio, 0)
        if "critical_angle_deg" in r:
            x = h/math.tan(math.radians(r["critical_angle_deg"]))
            s.line("CURVE", 0, -h, -x, 0)
            s.notes.append(f"滑面角 {r['critical_angle_deg']:.4g}°")
        s.notes.append(f"坡高 {h:g} m，水平比 {ratio:g}")
    elif cid == "PM05-004":
        x, y, radius = (r[k] for k in ("critical_cx_m", "critical_cy_m", "critical_R_m"))
        arc = [(x+radius*math.sin(math.radians(t)), -y-radius*math.cos(math.radians(t)))
               for t in range(-80, 81, 2)]
        for a, b in zip(arc, arc[1:]):
            s.line("CURVE", *a, *b)
        s.notes = [f"搜索圆半径 {radius:.4g} m", f"Fs = {r['Fs']:.5g}", "图示搜索弧，非开挖线"]
    elif cid == "PM05-008":
        pts = p["slip_polyline"]
        for (x, y), (u, v) in zip(pts, pts[1:]):
            s.line("CURVE", x, -y, u, -v)
        s.notes = [f"滑面折点共 {len(pts)} 个"]
    elif cid in ("PM05-005", "PM05-009", "PM05-010"):
        length = p.get("nail_length_m", p.get("anchor_length_m", p.get("bond_length_m")))
        dia = p.get("grout_diameter_mm", p.get("anchor_diameter_mm"))
        s.box("TIE", length, dia/1000)
        if cid == "PM05-010":
            x = length-p["bond_length_m"]
            s.line("WALL", x, 0, x, dia/1000)
        s.notes = [f"杆段长 {length:g} m", f"直径 {dia:g} mm", "轴向展开，未表达倾角"]
    elif cid == "PM05-006":
        s.box("WALL", p["wall_width_m"], p["excavation_depth_m"])
        s.notes = ["墙体开挖段，未表达嵌固段"]
    elif cid == "PM05-011":
        s.box("WALL", p["pile_diameter_mm"]/1000, p["pile_length_m"])
        s.notes = [f"桩径 {p['pile_diameter_mm']} mm"]
    elif cid == "PM06-001":
        b, h, slope = p["channel_bottom_width_m"], p["channel_depth_m"], p["channel_side_slope"]
        s.line("GROUND", -h*slope, h, 0, 0)
        s.line("BASE", 0, 0, b, 0)
        s.line("GROUND", b, 0, b+h*slope, h)
        s.notes = [f"沟长 {p['channel_length_m']} m", f"底宽 {b:g} m，深度 {h:g} m"]
    elif cid == "PM06-002":
        s.box("WALL", p["curtain_thickness_m"], p["curtain_embedment_m"])
        s.notes = [f"水头差 {p['head_diff_m']} m", "帷幕入土段"]
    else:
        w, h = values(p, "pit_length_m", "pit_width_m")
        count = int(r["n_wells"])
        require(0 < count <= 2000, "井数超出布置图适用范围")
        s.box("WALL", w, h)
        if wells is not None:
            require(len(wells) == count, "自定义井数与计算井数不同")
            for xy in wells:
                require(isinstance(xy, list) and len(xy) == 2 and
                        all(type(t) in (float, int) and math.isfinite(t) for t in xy), "井位须为有限坐标对")
            require(len(set(map(tuple, wells))) == count, "存在重复井位")
        for i in range(count):
            t = 2*(w+h)*i/count
            x = min(w, t) if t <= w+h else max(0, 2*w+h-t)
            y = min(h, max(0, t-w), 2*(w+h)-t)
            if wells is not None:
                x, y = wells[i]
            size = min(w, h)*.015
            s.line("WATER", x-size, y-size, x+size, y+size, f"W{i+1}")
        s.notes = [f"等距井位 {count} 口", f"沿周长间距 {2*(w+h)/count:.4g} m", "井位偏距须另核"]
        if wells is not None:
            s.notes = [f"自定义井位 {count} 口", "基坑左下角为原点，降深分布待核"]
            result.assumptions.append("坐标仅用于布井图，井数沿用大井法，未模拟干扰和降深等值线。")
    return Study(result, [s], [f"{c.name}：{c.actual:.6g} {c.unit}，限值 {c.limit:.6g} {c.unit}"
                              for c in result.checks], {})
