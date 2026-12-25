import math

from .registry import run_calculation
from .site_models import Sheet, Study, check_le, grid, require, values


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


def nail_stages(p):
    from dataclasses import replace
    from .base import CalcResult, positive, ranged, reject_unknown

    reject_unknown(p, {"excavation_depth_m", "slip_angle_deg", "rows", "stage_depths_m"})
    height = positive(p, "excavation_depth_m")
    angle = math.radians(ranged(p, "slip_angle_deg", 1, 89))
    rows, depths = p["rows"], p["stage_depths_m"]
    require(isinstance(rows, list) and 1 <= len(rows) <= 30, "须给出 1–30 排土钉")
    require(isinstance(depths, list) and 1 <= len(depths) <= 20, "须给出 1–20 个开挖深度")
    depths = [positive({"depth":d}, "depth") for d in depths]
    require(all(a < b for a,b in zip(depths, depths[1:])) and depths[-1] == height,
            "工步须逐步加深并到达最终坑底")
    positions = [positive(row, "depth_m") for row in rows]
    require(all(a < b for a,b in zip(positions, positions[1:])) and positions[-1] < height,
            "土钉须从上到下排列且位于最终坑底以上")
    checks, steps, sheets, history = [], [], [], []
    fields = {"nail_length_m", "grout_diameter_mm", "bar_diameter_mm", "bar_strength_MPa",
              "bond_strength_kPa", "nail_axial_design_kN", "direction_factor", "required_safety"}
    for i, depth in enumerate(depths, 1):
        section = Sheet(f"S{i} 土钉锚固剖面")
        section.line("WALL", 0, 0, 0, -depth)
        section.line("CURVE", -depth/math.tan(angle), 0, 0, -depth)
        active = []
        for j, (row, z) in enumerate(zip(rows, positions), 1):
            if z >= depth:
                break
            reject_unknown(row, fields | {"depth_m", "inclination_deg"})
            beta = math.radians(ranged(row, "inclination_deg", 0, 89))
            length = positive(row, "nail_length_m")
            require(positive(row, "bar_diameter_mm") < positive(row, "grout_diameter_mm"), "钢筋直径须小于注浆直径")
            cosine, sine = math.cos(beta), math.sin(beta)
            distance = (depth-z)/(sine+cosine*math.tan(angle))
            bond = length-distance
            require(bond > 1e-8, f"S{i} 第 {j} 排未穿过滑面")
            args = {k:v for k,v in row.items() if k in fields}
            args.update(excavation_depth_m=depth, bond_length_m=bond)
            trial = run_calculation("safety.pit_ground_soil_nail_composite", args)
            key = f"S{i}N{j}"
            checks.extend(replace(c, name=key+" "+c.name) for c in trial.checks)
            active.append(dict(row=j, bond_m=bond, **trial.results))
            x, y = -distance*cosine, -z-distance*sine
            section.line("TIE", 0, -z, x, y, key)
            section.line("BOND", x, y, -length*cosine, -z-length*sine, key+"B")
            steps.append(f"{key} 滑面前 {distance:.6g} m，锚固段 {bond:.6g} m，抗拔 {trial.results['Tu_used_kN']:.6g} kN，钢筋抗拉 {trial.results['T_bar_kN']:.6g} kN")
        history.append(dict(depth_m=depth, nails=active))
        section.notes = [f"开挖 {depth:g} m，已设 {len(active)} 排", "滑面后段按 BOND 层表示"]
        sheets.append(section)
    assumptions = ["直立开挖，滑面自各步坑底向坑外上倾 α，土钉向下倾 β。按各步开挖后已设钉状态计算，钉头低于或齐平坑底时未激活。",
                   "滑面前轴长 (H−z)/(sinβ+cosβ tanα)。抗拔按 πdL有效τ 乘输入方向折减，抗拉按钢筋截面乘强度。各排设计轴力由输入提供，工步间保持不变。"]
    result = CalcResult("safety.pit_ground_soil_nail_composite", "safety", "分步开挖土钉抗拔",
                        ["按几何截取及单钉抗拔模型，条款待核"], assumptions, p,
                        {"stage_count":len(depths), "pending_items":["整体稳定、施工暴露段、面层与钉头、轴力重分配待核"]}, checks)
    return Study(result, sheets, steps, {"rows":len(rows)}), history


def variant(cid, p):
    kind = VARIANTS[cid]
    if kind == "formwork_wall":
        require(p.get("aluminium_system", False) is (cid == "PM02-012"), "铝模选项与目录号冲突")
    wells = p.get("well_points_m") if cid == "PM06-003" else None
    args = p
    if cid=="PM01-023" and "deflection_table" in p:
        args=dict(p)
        table=args.pop("deflection_table")
        require(table in ("DB32/T5173-2025","DB42/T2133-2023"),"仅支持已核悬臂表")
    if cid == "PM06-003" and "well_points_m" in p:
        require(isinstance(wells, list), "well_points_m 须为坐标数组")
        args = {k: v for k, v in p.items() if k != "well_points_m"}
    if cid == "PM06-003" and "observation" in p:
        require(wells is not None and p.get("aquifer_type")=="confined","监测点叠加须给出承压井实际坐标")
        args = {k:v for k,v in args.items() if k!="observation"}
    result = run_calculation(kind if "." in kind else "safety."+kind, args)
    result.params = dict(p)
    r = result.results
    s = Sheet(result.title+" · 参数图")
    if "slip_points" in r:
        for layer,key in [("GROUND","ground_points"), ("CURVE","slip_points")]:
            pts = r[key]
            for i, ((x,z),(u,v)) in enumerate(zip(pts,pts[1:])):
                s.line(layer,x,-z,u,-v,f"{layer}{i+1}")
        start,end = r["slip_points"][0][0],r["slip_points"][-1][0]
        if "weighted_segments" in r:
            s.notes=[f"传递系数法，Ks={r['Fs']:.6g}","条块力由外部提供，待核"]
            steps=[f"第 {v['segment']} 段，传递权重 {v['weight']:.6g}，加权抗力 {v['resistance']:.6g}，加权下滑力 {v['drive']:.6g} kN/m"
                   for v in r["weighted_segments"]]
            steps.append(f"Ks = Σ加权抗力 / Σ加权下滑力 = {r['resisting_kN_m']:.6g} / {r['driving_kN_m']:.6g} = {r['Fs']:.6g}")
            return Study(result,[s],steps,{})
        water = p["water_depth_m"]
        s.line("WATER",start,-water,0.,-water)
        s.line("WATER",0.,-water,end,-max(water,p["slope_height_m"]))
        for j,row in enumerate(r["slices"],1):
            s.line("SOIL", row["x"], -max(0.,row["x"]/p["slope_ratio_hv"]),row["x"],-row["z0"],f"S{j}")
        s.notes = [f"{r['method']} · {r['slice_count']} 条",f"F = {r['Fs']:.6g}",f"水位埋深 {water:g} m"]
        steps = [f"S{i} 层 {v['layer']+1}，b={v['b']:.5g} m，W={v['W']:.6g} kN/m，"
                 f"u={v['u']:.5g} kPa，抗力项 {v['resist']:.6g}，下滑项 {v['drive']:.6g}"
                 for i,v in enumerate(r["slices"],1)]
        if "analytic_minimum" in r:
            s.notes.append(f"控制角 {r['critical_angle_deg']:.5g}°")
            steps.insert(0,f"解析最小值，a={r['analytic_a']:.6g}，ω={r['critical_angle_deg']:.6g}°，Ks,min={r['analytic_minimum']:.6g}。")
        if "surface_trials" in r:
            control = r["control_surface"]
            s.notes.append(f"控制滑面 {control}，另列其余候选")
            for trial in r["surface_trials"]:
                no, points = trial["id"], trial["slip_points"]
                steps.append(f"候选 {no}，F = {trial['Fs']:.8g}" + ("，控制" if no == control else ""))
                if no != control:
                    for j, ((x,z),(u,v)) in enumerate(zip(points,points[1:]), 1):
                        s.line("ALTERNATE",x,-z,u,-v,f"A{no}-{j}")
        steps.append(f"F = {r['resisting_kN_m']:.6g} / {r['driving_kN_m']:.6g} = {r['Fs']:.6g}")
        return Study(result,[s],steps,{"slices":r["slice_count"]})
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
        if cid=="PM01-023" and "deflection_table" in p:
            limit=2*a*1000/400
            r["regional_limit_mm"]=limit
            result.checks.append(check_le("地区悬臂梁挠度",r["deflection_mm"],limit,"mm"))
            result.assumptions.append(f"{table} 随包图，悬臂计算跨度取挑长两倍，另核 2L/400，原筛查仍保留。")
            s.notes.append(f"{table}，2L/400 = {limit:g} mm")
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
            if "observation" in p:
                from .base import check_ge, reject_unknown, req_finite
                obs = p["observation"]
                reject_unknown(obs,{"x_m","y_m","elapsed_time_d","storage_coeff"})
                ox,oy = req_finite(obs,"x_m"),req_finite(obs,"y_m")
                rate = r["Qd_m3_d"]/count
                parts = []
                for wx,wy in wells:
                    one = run_calculation("safety.pit_water_theis_drawdown",dict(
                        distance_m=math.hypot(wx-ox,wy-oy),transmissivity_m2_d=r["T_eq_m2_d"],
                        pumping_rate_m3_d=rate,storage_coeff=obs["storage_coeff"],
                        elapsed_time_d=obs["elapsed_time_d"],target_drawdown_m=p["drawdown_m"]))
                    parts.append(one.results["s_m"])
                total = math.fsum(parts)
                r.update(drawdown_contributions_m=parts,observation_drawdown_m=total)
                result.checks.append(check_ge("观测点叠加降深",total,p["drawdown_m"],"m"))
                result.assumptions.append(f"均质无限承压层完整井同时等流量抽水，每井 {rate:.5g} m³/d，叠加 Theis 解。边界效应待核。")
                s.line("OBS",ox-size,oy+size,ox+size,oy-size,"OBS1")
                s.notes.append(f"观测点 O1 降深 {total:.5g} m")
            else:
                result.assumptions.append("坐标仅用于布井图，井数沿用大井法，未模拟干扰和降深等值线。")
    return Study(result, [s], [f"{c.name}：{c.actual:.6g} {c.unit}，限值 {c.limit:.6g} {c.unit}"
                              for c in result.checks], {})
