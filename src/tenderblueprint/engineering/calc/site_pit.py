"""单位宽板桩的固定端试算。侧压分段积分，弹性支点按安装时位移锁定。"""
import math

from . import pit_ground as ground
from .base import CalcResult, non_negative, positive, ranged, reject_unknown, req_int, check_ge
from .site_models import Sheet, Study, check_le, require, values


def _loads(profile, depth):
    layers, water, q, mode, inside = profile
    boundaries = sorted(set(ground._profile_points(*profile[:4], 0., depth)) | {min(inside, depth)})
    # 三点 Gauss 对分段线性荷载乘三次柔度多项式精确积分。
    for low, high in zip(boundaries, boundaries[1:]):
        mid, half = (high+low)/2, (high-low)/2
        for t, w in ((-math.sqrt(.6), 5/9), (0, 8/9), (math.sqrt(.6), 5/9)):
            z = mid + t*half
            a, b, _ = ground._pressure_at(z, layers, water, q, mode)
            yield z, (a+b-ground.GAMMA_W*max(0., z-inside))*half*w


def _solve(profile, depth, toe, ei, active):
    import numpy as np

    def flex(z, t):
        a, b = sorted((toe-z, toe-t))
        return a*a*(3*b-a)/(6*ei)

    def free(z):
        # 在观测点拆开荷载区间，以保持每段柔度是同一多项式。
        full = sum(f*flex(z, t) for t, f in forces)
        if 0 < z < depth:
            # t < z 部分用真实柔度，其余用 t 侧多项式的全域积分减重叠段。
            def tail(t):
                return (toe-t)**2*(3*(toe-z)-(toe-t))/(6*ei)
            full = sum(f*tail(t) for t, f in forces) + sum(
                f*(flex(z, t)-tail(t)) for t, f in _loads(profile, z))
        return full

    forces = list(_loads(profile, depth))
    reactions = {}
    if active:
        matrix = [[flex(i, j) + (1/active[i][0] if i == j else 0)
                   for j in active] for i in active]
        rhs = [free(i)-active[i][1] for i in active]
        require(np.linalg.cond(matrix) < 1e12, "支承方程病态，停止试算")
        for z, value in zip(active, np.linalg.solve(matrix, rhs)):
            require(value >= -1e-8, "支撑出现拉力，压杆模型不适用")
            reactions[z] = max(0., float(value))

    def displacement(z):
        return free(z) - sum(v*flex(z, t) for t, v in reactions.items())

    def section(z):
        loads = list(_loads(profile, min(z, depth))) if z > 0 else []
        loads.extend((t, -v) for t, v in reactions.items() if t <= z)
        return sum(f for _, f in loads), sum((z-t)*f for t, f in loads)

    return reactions, displacement, section, sum(f for _, f in forces)


def trench(p, history, width, length, steps, sheets, checks):
    panel = p["boarding"]
    reject_unknown(panel, {"direction", "bay_m", "board_width_m", "moment_limit_kNm", "end_limit_kN"})
    direction = panel["direction"]
    require(direction in ("horizontal", "vertical"), "挡板方向须为 horizontal 或 vertical")
    bay, strip, cap, limit = values(panel, "bay_m", "board_width_m", "moment_limit_kNm", "end_limit_kN")
    horizontal = direction == "horizontal"
    height = history[-1]["depth_m"]
    require(bay <= (length if horizontal else height) and strip <= (height if horizontal else length),
            "挡板支距或板宽超过沟槽")
    sheet = Sheet("沟槽挡板与支承大样")
    sheet.box("FRAME", bay if horizontal else strip, strip if horizontal else bay)
    for x in (0, bay):
        if horizontal:
            sheet.line("POST", x, 0, x, strip)
        else:
            sheet.line("BEAM", 0, x, strip, x)
    sheet.notes = ["横挡板，竖向立柱" if horizontal else "竖挡板，水平围檩",
                   f"支距 {bay:g} m，板宽 {strip:g} m", f"槽宽 {width:g} m"]
    for item in history:
        pressure = max(abs(row[1]) for row in item["z_p_V_M_mm"])
        q = pressure*strip
        moment, reaction = q*bay**2/8, q*bay/2
        stage = item["stage"]
        item["boarding"] = {"direction": direction, "q_kN_m": q, "moment_kNm": moment, "end_kN": reaction}
        checks.extend([check_le(f"S{stage} 挡板弯矩", moment, cap, "kN·m"),
                       check_le(f"S{stage} 挡板端反力", reaction, limit, "kN")])
        steps.append(f"S{stage} 挡板采样净压幅值 {pressure:.6g} kPa，q = pB = {q:.6g} kN/m，"
                     f"M = qL²/8 = {moment:.6g} kN·m，R = qL/2 = {reaction:.6g} kN")
    sheets.append(sheet)


def dry_slip(study, data):
    require(isinstance(data,dict),"滑面复核须为对象")
    reject_unknown(data,{"slices","required_K","dry"})
    require(data.get("dry") is True,"随包简式仅支持明确无孔压的工况")
    limit=positive(data,"required_K")
    rows=data.get("slices")
    require(isinstance(rows,list) and 2<=len(rows)<=200,"须提供 2–200 条同一滑面的竖条")
    sheet=Sheet("外部给定滑面 · 条底展开")
    terms=[]
    x=z=0.
    study.steps.append("随包图 4.3.02，单位宽无孔压，G = qb + W，Ks = Σ(cℓ + G cosα tanφ) / Σ(G sinα)。")
    for i,row in enumerate(rows,1):
        require(isinstance(row,dict),"条分参数须为对象")
        reject_unknown(row,{"width_m","weight_kN_m","surcharge_kPa","alpha_deg","friction_deg","cohesion_kPa"})
        b,w=values(row,"width_m","weight_kN_m")
        q=non_negative(row,"surcharge_kPa")
        c=non_negative(row,"cohesion_kPa")
        alpha=math.radians(ranged(row,"alpha_deg",-89.9,89.9))
        phi=math.radians(ranged(row,"friction_deg",0,89.9))
        length=b/math.cos(alpha)
        g=q*b+w
        resistance=c*length+g*math.cos(alpha)*math.tan(phi)
        drive=g*math.sin(alpha)
        require(math.isfinite(resistance) and math.isfinite(drive),"条分计算超出数值范围")
        terms.append((resistance,drive))
        end=z-b*math.tan(alpha)
        sheet.line("CURVE",x,z,x+b,end,f"S{i}")
        x,z=x+b,end
        study.steps.append(f"条 {i}，ℓ={length:.6g} m，G={g:.6g}，抗力={resistance:.6g}，下滑力={drive:.6g} kN/m")
    resisting=math.fsum(t[0] for t in terms)
    driving=math.fsum(t[1] for t in terms)
    require(driving>0,"总下滑力须为正")
    ks=resisting/driving
    require(math.isfinite(ks),"稳定系数超出数值范围")
    study.result.results.update(dry_Ks=ks,dry_resisting_kN_m=resisting,dry_driving_kN_m=driving)
    study.result.checks.append(check_ge("给定干态滑面稳定系数",ks,limit,"-"))
    study.result.assumptions.append("外部独立条分复核。条重不含附加荷载，条底取直线。滑面与主体工况的一致性、控制面搜索和限值依据待核。")
    study.steps.append(f"Ks = {resisting:.6g}/{driving:.6g} = {ks:.6g}，输入限值 {limit:g}")
    sheet.notes=[f"干态给定滑面 {len(rows)} 条，Ks={ks:.6g}","按输入宽度与倾角展开，位置待核"]
    study.sheets.append(sheet)


def staged_pit(cid, p):
    reject_unknown(p, {"layers", "surcharge_kPa", "stages", "fixity_depth_m", "EI_kNm2",
                       "moment_limit_kNm", "displacement_limit_mm", "pit_width_m", "pit_length_m"}
                   | ({"boarding"} if cid == "PM05-003" else {"embedment_m","sidewall_grade"}))
    toe, ei, mlim, dlim, width, length = values(
        p, "fixity_depth_m", "EI_kNm2", "moment_limit_kNm", "displacement_limit_mm",
        "pit_width_m", "pit_length_m")
    q = non_negative(p, "surcharge_kPa")
    require(isinstance(p["layers"], list) and 1 <= len(p["layers"]) <= 40, "土层数量需为 1–40")
    for layer in p["layers"]:
        reject_unknown(layer, {"unit_weight_kN_m3", "saturated_unit_weight_kN_m3", "thickness_m",
                               "friction_deg", "cohesion_kPa"})
        positive(layer, "saturated_unit_weight_kN_m3")
    layers = ground._parse_layers(p["layers"])
    require(toe <= layers[-1].bot_m, "等效固端超过勘察深度")
    stages = p["stages"]
    require(isinstance(stages, list) and 1 <= len(stages) <= 24, "施工步数量须为 1–24")
    pile = None
    if "embedment_m" in p:
        pile = positive(stages[-1], "depth_m") + positive(p, "embedment_m")
        require(toe <= pile <= layers[-1].bot_m, "实际桩底须覆盖等效固端并位于勘察范围内")
    active, history, checks, steps, sheets = {}, [], [], [], []
    if pile is not None:
        steps.append(f"桩长 = 最终挖深 + 入土 = {pile:g} m，计算固端深 {toe:g} m，固端以下仅作几何表达")
    prev = 0.
    plan = Sheet("围护平面")
    plan.box("WALL", length, width)
    plan.notes = [f"坑长 {length:g} m，坑宽 {width:g} m", "按单位宽度取剖面，支撑平面位置待核"]
    sheets.append(plan)
    for i, event in enumerate(stages, 1):
        reject_unknown(event, {"depth_m", "water_depth_m", "inside_water_depth_m", "install", "remove_m"})
        depth = positive(event, "depth_m")
        water = non_negative(event, "water_depth_m")
        require(prev <= depth < toe and water <= layers[-1].bot_m, "开挖逆序、超出固端或水位越界")
        inside = non_negative(event, "inside_water_depth_m") if "inside_water_depth_m" in event else depth
        require(inside <= layers[-1].bot_m, "坑内水位越界")
        profile = layers, water, q, "split", inside
        require(not ("remove_m" in event and "install" in event), "换撑须分步")
        if "remove_m" in event:
            z = positive(event, "remove_m")
            require(z in active, "拆除未安装支撑")
            del active[z]
        if "install" in event:
            item = event["install"]
            reject_unknown(item, {"depth_m", "stiffness_kN_m", "capacity_kN"})
            z, k, cap = values(item, "depth_m", "stiffness_kN_m", "capacity_kN")
            require(z < depth and z not in active, "支撑未露出或重复安装")
            _, u0, _, _ = _solve(profile, depth, toe, ei, active)
            active[z] = (k, u0(z), cap)
        reactions, u, section, force = _solve(profile, depth, toe, ei, active)
        xs = sorted({toe*j/40 for j in range(41)} | {depth, min(inside, depth), *active,
                     *ground._profile_points(*profile[:4], 0., depth)})
        rows = []
        for z in xs:
            v, m = section(z)
            a, b, _ = ground._pressure_at(z, *profile[:4])
            b -= ground.GAMMA_W*max(0., z-inside)
            rows.append([z, a+b if z <= depth else 0., v, m, u(z)*1000])
        peak = max(rows, key=lambda row: abs(row[3]))
        drift = max(rows, key=lambda row: abs(row[4]))
        checks += [check_le(f"S{i} 采样弯矩", abs(peak[3]), mlim, "kN·m"),
                   check_le(f"S{i} 采样位移", abs(drift[4]), dlim, "mm")]
        for z, v in reactions.items():
            checks.append(check_le(f"S{i} 深{z:g}m支撑反力", v, active[z][2], "kN"))
        history.append({"stage": i, "depth_m": depth, "water_m": water, "inside_water_m": inside, "force_kN": force,
                        "reaction_kN": {str(z): v for z, v in reactions.items()},
                        "moment_kNm": peak[3], "moment_depth_m": peak[0],
                        "displacement_mm": drift[4], "displacement_depth_m": drift[0],
                        "z_p_V_M_mm": rows})
        steps += [f"S{i} 挖深 {depth:g} m，水位埋深 {water:g} m，∫(pa + pw) dz = {force:.5g} kN",
                  f"ΣR = {sum(reactions.values()):.5g} kN，固端剪力 = {rows[-1][2]:.5g} kN",
                  f"采样控制弯矩 {peak[3]:.5g} kN·m @ {peak[0]:.4g} m，位移 {drift[4]:.5g} mm @ {drift[0]:.4g} m"]
        face = Sheet(f"S{i} 围护剖面")
        face.line("WALL", 0, 0, 0, -toe)
        face.line("GROUND", -width/2, 0, 0, 0)
        face.line("GROUND", 0, -depth, width/2, -depth)
        face.line("WATER", -width/2, -water, 0, -water)
        if inside < depth:
            face.line("WATER", 0, -inside, width/2, -inside)
        for layer in layers:
            if layer.bot_m < toe:
                face.line("SOIL", -width/2, -layer.bot_m, 0, -layer.bot_m)
        for z in active:
            face.line("STRUT", 0, -z, width/2, -z, f"S{i}-{z:g}")
        face.notes = [f"开挖 {depth:g} m", f"地下水埋深 {water:g} m", f"在用支撑 {len(active)} 道", f"等效固定深度 {toe:g} m"]
        if pile is not None:
            face.line("WALL", 0, -toe, 0, -pile, "PILE-TAIL")
            face.line("BASE", -width*.03, -toe, width*.03, -toe, "FIXITY")
            face.notes.append(f"实际桩长 {pile:g} m，当前入土 {pile-depth:g} m")
            history[-1]["embedded_m"] = pile-depth
            bearing = ground._layer_at(layers,pile)
            heave = ground.pit_heave(dict(excavation_depth_m=depth,embed_depth_m=pile-depth,
                                          gamma_bearing_kN_m3=bearing.gamma_kN_m3,
                                          cohesion_bearing_kPa=bearing.cohesion_kPa,
                                          friction_bearing_deg=bearing.friction_deg,surcharge_kPa=q))
            from dataclasses import replace
            checks.extend(replace(c,name=f"S{i} "+c.name) for c in heave.checks)
            history[-1]["heave"] = heave.results
            steps.extend(f"S{i} "+a for a in heave.assumptions)
            face.notes.append(f"抗隆起试算 {heave.results['Kb_jgj120']:.5g}，覆土分层待核")
        chart = Sheet(f"S{i} 侧压、剪力、弯矩与位移")
        for j, unit in enumerate(("kPa", "kN", "kN·m", "mm"), 1):
            top = max(abs(r[j]) for r in rows)
            origin = (j-1)*toe*.55
            chart.line("AXIS", origin, 0, origin, -toe)
            chart.notes.append(f"{('p','V','M','u')[j-1]} 峰值幅度 {top:.5g} {unit}")
            scale = toe*.23/(top or 1.)
            for a, b in zip(rows, rows[1:]):
                chart.line("CURVE", origin+a[j]*scale, -a[0], origin+b[j]*scale, -b[0])
        chart.notes.append("横向各自归一，纵向为深度")
        sheets += [face, chart]
        prev = depth
    require(cid != "PM05-003" or any(s["reaction_kN"] for s in history), "沟槽支撑工况缺少设撑步骤")
    trench_case = cid == "PM05-003"
    if trench_case and "boarding" in p:
        trench(p, history, width, length, steps, sheets, checks)
    control = max(history, key=lambda s: abs(s["moment_kNm"]))
    drift = max(history, key=lambda s: abs(s["displacement_mm"]))
    steps.append(f"采样包络，弯矩 S{control['stage']}，位移 S{drift['stage']}")
    result = CalcResult("safety.trench_support" if trench_case else "safety.pit_staged_strip",
                        "safety", "沟槽分步支撑试算" if trench_case else "板桩分步围护试算",
                        ["固定端弹性梁力学试算，支护适用标准及条款待核"],
                        ["等效固端由用户指定，单位宽度，仅开挖面以上分层主动土压与内外净水压。未设坑内水位按排至坑底计。",
                         "压杆为线弹性弹簧，安装时零初力。柔度 f = a²(3b−a)/(6EI)，a ≤ b 为距固端距离。",
                         "(f + diag(1/k))R = u自由 − u安装，M = ∫p(z)(x−z)dz − ΣR(x−z撑)。",
                         "内力位移按离散点筛查，未模拟土体回弹、被动区、坑底稳定及真实嵌固。"],
                        p, {"control_stage": control["stage"], "stage_count": len(stages),
                            "displacement_stage": drift["stage"], "pile_length_m": pile,
                            "boarding_status": ("strip_only" if "boarding" in p else "pending") if trench_case else "na",
                            "pending_items": ["固端、支撑刚度、坑底稳定和嵌固深度须专项核验"]}, checks)
    if "sidewall_grade" in p:
        grade=req_int(p,"sidewall_grade",1,3)
        gamma={1:1.1,2:1.0,3:.9}[grade]
        result.results.update(sidewall_grade=grade,sidewall_importance=gamma)
        plan.notes.append(f"侧壁 {grade} 级，重要性系数 {gamma:g}")
        steps.append(f"随包基坑侧壁表，{grade} 级 γ₀ = {gamma:g}。组合施加位置待核，未乘入内力。")
    if not trench_case:
        steps.append("Ka = tan²(45°−φ/2)，主动土压按有效竖向应力乘 Ka 减 2c√Ka，负值截零。水压另计。")
        for layer in layers:
            steps.append(f"第 {layer.idx+1} 层 φ={layer.friction_deg:g}°，Ka={ground._ka(layer.friction_deg):.6g}，Kp={ground._kp(layer.friction_deg):.6g}（被动仅列系数）。")
    if trench_case:
        result.assumptions.append("挡板按各阶段采样净压最大幅值满布简支单板，围檩及连接另核。" if "boarding" in p
                                  else "缺挡板参数，仅验支撑，挡板传力待核。")
    return Study(result, sheets, steps, {"perimeter_m": 2*(length+width)}), history
