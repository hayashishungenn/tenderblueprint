"""施工书图共享模型。长度 m，力 kN，面压 kPa。所有输出限试算。"""
import math
from dataclasses import dataclass, field

from .base import CalcResult, check_le as legacy_le, positive, non_negative, req_int, reject_unknown
from .registry import run_calculation


@dataclass
class Sheet:
    title: str
    lines: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def line(self, layer, x, y, u, v, member=""):
        if (x, y) != (u, v):
            self.lines.append((layer, x, y, u, v, member or f"{layer}-{len(self.lines)+1}"))

    def box(self, layer, w, h, x=0, y=0):
        self.line(layer, x, y, x+w, y)
        self.line(layer, x+w, y, x+w, y+h)
        self.line(layer, x+w, y+h, x, y+h)
        self.line(layer, x, y+h, x, y)


@dataclass
class Study:
    result: CalcResult
    sheets: list[Sheet]
    steps: list
    quantities: dict


def check_le(name, actual, limit, unit):
    from dataclasses import replace

    item = legacy_le(name, actual, limit, unit)
    return replace(item, passed=item.actual <= item.limit)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def values(p, *keys):
    return [positive(p, k) for k in keys]


def grid(height, step):
    n = math.ceil(height / step)
    require(1 <= n <= 120, "步数超出出图范围 1–120")
    return [i * step for i in range(n)] + [height]


def open_frame_wind(data,step,spacing):
    require(isinstance(data,dict),"敞开架挡风表须为参数对象")
    reject_unknown(data,{"type","diagonal_mm","fully_braced","w0_kPa","mu_z"})
    kind=data.get("type")
    require(kind in ("B","Z"),"敞开式支撑架仅列 B、Z 型")
    columns,diameter,table={
        "B":((.3,.6,.9,1.2,1.5),38.,(
            (.2576,.1771,.1503,.1369,.1288),(.3423,.2004,.1559,.1352,.1235),
            (.3245,.1805,.1340,.1117,.0989),(.1852,.1047,.1237,.1007,.0868))),
        "Z":((.6,.9,1.2,1.5,1.8),48.3,(
            (.1971,.1636,.1469,.1368,.1301),(.2365,.1817,.1563,.1421,.1331),
            (.2164,.1589,.1313,.1154,.1053),(.1247,.1483,.1197,.1030,.0923))),
    }[kind]
    heights=(.5,1.,1.5,2.)
    require(step in heights and spacing in columns,"迎风面纵距或步距超出表格节点，未做插值")
    i,j=heights.index(step),columns.index(spacing)
    bracket=i==0 or (i==3 and j<(2 if kind=="B" else 1))
    require(data.get("fully_braced") is (not bracket),"括号项限无相应斜杆，其余项须迎风面满布竖向斜杆")
    w0,mu_z=values(data,"w0_kPa","mu_z")
    if bracket:
        require("diagonal_mm" not in data,"无相应斜杆时不传斜杆直径")
    else:
        require(positive(data,"diagonal_mm")==diameter,"斜杆外径与表注不匹配")
    phi=table[i][j]
    return phi,1.2*phi,1.2*phi*w0*mu_z


def bearing_reference(data, scaffold):
    require(isinstance(data,dict),"地基取值须提供分类和未折减特征值")
    reject_unknown(data,{"category","fak_kPa"})
    factors=({"granular":.4,"clay":.5,"rock_concrete":1.} if scaffold else
             {"natural_granular":.8,"fill_granular":.4,"natural_fine":.9,
              "fill_fine":.5,"rock_concrete":1.})
    category=data.get("category")
    require(isinstance(category,str) and category in factors,"地基类别与所选表不匹配")
    fak=positive(data,"fak_kPa")
    k=factors[category]
    source="脚手架地基承载力调整表" if scaffold else "模板随包表 5.2.6"
    symbol="kc" if scaffold else "mf"
    return k*fak,k,f"{source}，{category}，{symbol} × fak = {k:g} × {fak:g} = {k*fak:g} kPa。适用条件与现场处理待核。"


def frame(cid, p):
    systems = {4: "fastener", 5: "portal", 7: "bowl", 9: "disklock"}
    kind = systems[int(cid[-3:])]
    bays = req_int(p, "bays", 1, 60)
    x, h, step = values(p, "longitudinal_spacing_m", "height_m", "step_m")
    y = positive(p, "width_m" if kind == "disklock" else "transverse_spacing_m")
    args = {k: v for k, v in p.items() if k != "bays"}
    require(args.get("standard_mode") is True, "整包须显式设置 standard_mode=true")
    if kind=="fastener" and "bearing_reference" in args:
        require("foundation_capacity_kPa" not in args and "slab_reaction_limit_kN" not in args,
                "地基折减与直接给限值或楼板支承互斥")
        capacity,kc,note=bearing_reference(args.pop("bearing_reference"),True)
        args["foundation_capacity_kPa"]=capacity
    result = run_calculation("safety.scaffold_" + kind, args)
    result.params=dict(p)
    r = result.results
    levels = grid(h, step)
    length = bays * x
    plan, elev, section = Sheet("双排架平面"), Sheet("架体纵立面"), Sheet("横向剖面")
    plan.box("FRAME", length, y)
    section.box("FRAME", y, h)
    for j in range(bays+1):
        key = f"P{j+1}"
        plan.line("POST", j*x, 0, j*x, y, key)
        elev.line("POST", j*x, 0, j*x, h, key)
    for z in levels:
        elev.line("FRAME", 0, z, length, z)
        section.line("FRAME", 0, z, y, z)
    plan.notes = [f"纵距 {x:g} m × {bays} 跨", f"横距 {y:g} m", p["tube_spec"]]
    elev.notes = [f"高度 {h:g} m", f"标准步距 {step:g} m", f"顶段 {levels[-1]-levels[-2]:g} m"]
    section.notes = [f"双排横距 {y:g} m", "剪刀撑与端部构造待复核"]
    sheets = [plan, elev, section]
    steps = [f"纵向总长 = {x:g} × {bays} = {length:g} m，分段数 {len(levels)-1}"]
    if kind == "fastener":
        tx, tz, arm, area = values(p, "tie_horizontal_spacing_m", "tie_spacing_m",
                                  "tie_length_m", "base_area_m2")
        require(tx >= x and tz >= step and tx <= length and tz <= h, "连墙网格超出架体或小于一跨一步")
        for j in range(1, math.floor(length/tx+1e-9)+1):
            for k in range(1, math.floor(h/tz+1e-9)+1):
                elev.line("TIE", j*tx-x*.06, k*tz-step*.06, j*tx+x*.06, k*tz+step*.06, f"T{j}-{k}")
        tie, base = Sheet("连墙件受力节点"), Sheet("垫板承压平面")
        tie.line("WALL", 0, -arm*.3, 0, arm*.3)
        tie.line("TIE", 0, 0, arm, 0)
        tie.line("POST", arm, -arm*.3, arm, arm*.3)
        tie.notes = [f"连墙杆长 {arm:g} m", f"网格 {tx:g} × {tz:g} m", f"轴力 {r['Nl_std_kN']:.4f} kN"]
        side = math.sqrt(area)
        base.box("BASE", side, side)
        if "bearing_reference" in p:
            r.update(bearing_factor=kc,adjusted_capacity_kPa=capacity)
            steps.append(note)
            result.assumptions.append(note)
        base.notes = ["等面积方形示意，实际尺寸待核", f"承压面积 {area:g} m²", f"基底压力 {r['pbase_standard_kPa']:.4f} kPa"]
        if "bearing_reference" in p:
            base.notes.append(f"地基系数 {kc:g}，折减后 {capacity:g} kPa")
        if "slab_reaction_limit_kN" in p:
            base.title = "楼板支承与垫板"
            base.notes[-1] = f"单点反力 {r['slab_reaction_kN']:.4f} kN"
            base.notes.append("冲切与下层回顶待核")
            section.line("SLAB", -y/5, 0, y*1.2, 0)
            section.notes.append("楼板支承，厚度待核")
            steps.append(f"楼板支点 Nk = NGk + NQk = {r['slab_reaction_kN']:.6g} kN")
        grade, factor = r["auto_safety_grade"], r["auto_importance_factor"]
        source = f"全国扣件式，手册第 86 页自动判级：总高 {h:g} m，{grade} 级，结构重要性系数 {factor:g}。"
        r.setdefault("pending_items", []).append("重要性系数进入各组合的位置待实测")
        elev.notes.append(f"自动等级 {grade}，重要性系数 {factor:g}")
        steps.append(source)
        sheets += [tie, base]
        steps += [f"Aw = {tx:g} × {tz:g} = {r['Aw_m2']:g} m²",
                  f"Nl = 1.4 × {r['wk_kPa']:g} × {r['Aw_m2']:g} + 3 = {r['Nl_std_kN']:.6g} kN",
                  f"无风 N = 1.2 NG + 1.4 NQ = {r['N_no_wind_kN']:.6g} kN",
                  f"组合风 N = 1.2 NG + 0.9 × 1.4 NQ = {r['N_wind_kN']:.6g} kN",
                  f"Mw = 0.9 × 1.4 × {r['wk_kPa']:g} × {x:g} × {step:g}² / 10 = {r['Mw_kNm']:.6g} kN·m"]
    return Study(result, sheets, steps, {"posts": 2*(bays+1), "post_length_m": 2*(bays+1)*h})


# 编号只决定体系与节点拓扑。额定值必须由调用方按相应体系和工况给出。
SUPPORT = {19: "扣件", 20: "扣件", 23: "碗扣", 24: "碗扣", 25: "盘扣", 26: "盘扣",
           28: "轮扣", 29: "轮扣", 36: "扣件", 38: "碗扣", 39: "盘扣", 40: "轮扣",
           41: "门架", 42: "重型门架", 43: "工具式", 44: "木撑"}


def frame_layout(p,checks,steps,detail,plan):
    if any(k in p for k in ("frame_width_m","frame_clear_m","frame_span_m")):
        frame,frame_span=values(p,"frame_width_m","frame_span_m")
        gap=non_negative(p,"frame_clear_m")
        distance=frame+gap
        detail["frame_pitch_m"]=distance
        checks.extend([check_le("手册建议门架列距", distance, 1.8, "m"),
                       check_le("手册建议门架跨距", frame_span, 1.5, "m")])
        steps.append(f"手册第 286、320–321 页，门架列距 = {frame:g} + {gap:g} = {distance:g} m，跨距 {frame_span:g} m。独立核对布置，梁模限门架平行梁跨，未自动重排支点。")
        plan.notes.append(f"另核门架列距 {distance:g} m，跨距 {frame_span:g} m，方向待核")


def shoring(cid, p):
    number = int(cid[-3:])
    beam = number < 36
    shared = number in {19, 23, 25, 28}
    keys = ("span_m", "width_m", "slab_m", "density_kN_m3", "support_height_m",
            "step_m", "post_capacity_kN", "joist_capacity_kNm", "base_area_m2",
            "soil_capacity_kPa", "panel_pitch_m", "panel_mm", "panel_E_MPa",
            "panel_strength_MPa", "deflection_limit_mm")
    extra = {"point_loads", "continuous", "extra_posts_m", "longitudinal_limit_kNm"} if number in (25, 26, 39) else set()
    if number == 41:
        extra.update({"frame_width_m","frame_clear_m","frame_span_m"})
    if number == 38:
        extra.add("post_grade")
    if number in (25, 26, 39):
        extra.update({"top_step_m", "jack_overhang_m"})
        extra.add("open_frame_wind")
    inputs=p
    if "bearing_reference" in p:
        require("soil_capacity_kPa" not in p,"折减表与直接给限值互斥")
        extra.add("bearing_reference")
        capacity,kc,note=bearing_reference(p["bearing_reference"],False)
        inputs={**p,"soil_capacity_kPa":capacity}
    reject_unknown(p, set(keys) | extra | {"surface_kPa", "bays"} | ({"beam_width_m", "beam_height_m"} if beam else set()))
    (span, width, slab, density, h, step, cap, mcap, area, soil, pitch, thick, elastic,
     strength, limit) = values(inputs, *keys)
    bays = req_int(p, "bays", 1, 60)
    q = non_negative(p, "surface_kPa") + slab*density
    b, d = values(p, "beam_width_m", "beam_height_m") if beam else (0, 0)
    require(not beam or (b < width and slab < d and d-slab < h), "梁宽须小于支承宽，梁高须大于板厚且梁底高于支承面")
    require(step <= h and pitch <= span, "步距或面板跨度超出范围")
    # 以板全宽计自重，仅叠加下挂梁体，避免重复计量。
    line = b*(d-slab)*density
    total = span*bays*(q*width + line)
    plan, elev, cut = Sheet("支撑立杆平面"), Sheet("纵向支架立面"), Sheet("梁板支撑横剖面" if beam else "板底支撑剖面")
    plan.box("FRAME", span*bays, width)
    cut.box("SLAB", width, slab, 0, h)
    if beam:
        cut.box("BEAM", b, d-slab, (width-b)/2, h-d+slab)
        for y in ((width-b)/2, (width+b)/2):
            plan.line("BEAM", 0, y, bays*span, y)
    rows = [0, width] if shared or not beam else [0, width/2, width]
    loads = {}
    continuous = p.get("continuous", False)
    require(type(continuous) is bool, "continuous 须为布尔值")
    detail = {}
    if continuous:
        from .site_continuous import transfer

        require("point_loads" not in p, "连续模型暂不接收集中力")
        rows, loads, detail = transfer(p, shared, beam, span, bays, width, line, q)
    else:
        require("extra_posts_m" not in p and "longitudinal_limit_kNm" not in p, "加柱与纵梁限值须启用连续模型")
    for i in range(bays+1):
        tributary = span/2 if i in (0, bays) else span
        for j, y in enumerate(rows):
            center = y == width/2
            key = f"P{i+1}-{j+1}"
            if not continuous:
                loads[key] = tributary * (line if center else (q*width + (line if shared else 0))/2)
            radius = min(width, span)*.025
            plan.line("MARK", i*span-radius, y, i*span+radius, y, key)
            plan.line("MARK", i*span, y-radius, i*span, y+radius, key)
            if not j:
                elev.line("POST", i*span, 0, i*span, h, key)
            if not i:
                under = beam and abs(y-width/2) <= b/2
                if number == 26:
                    under = 0 < j < len(rows)-1
                cut.line("POST", y, 0, y, h-d+slab if under else h, key)
    levels = grid(h, step)
    if "top_step_m" in p or "jack_overhang_m" in p:
        top_step = positive(p, "top_step_m")
        overhang = non_negative(p, "jack_overhang_m")
        top = h-overhang
        require(top_step <= step and top_step < top, "顶层步距应小于可用高度且不超过最大步距")
        levels = grid(top-top_step, step)+[top]
        detail.update(top_ledger_m=top, previous_ledger_m=top-top_step)
    for level in levels:
        elev.line("FRAME", 0, level, span*bays, level)
    if number == 26:
        for y in rows[1:-1]:
            if abs(y-width/2) > b/2:
                edge = (width-b)/2 if y < width/2 else (width+b)/2
                cut.line("BEAM", y, h-d+slab, edge, h-d+slab, "BEAM-SEAT")
    points = p.get("point_loads", [])
    require(isinstance(points, list) and len(points) <= 80, "point_loads 应为不超过 80 项的数组")
    point_steps = []
    extra_m = [0.]*(bays+1)
    for idx, point in enumerate(points, 1):
        reject_unknown(point, {"x_m", "y_m", "kN"})
        x = non_negative(point, "x_m")
        y = non_negative(point, "y_m")
        force = positive(point, "kN")
        require(x <= span*bays and y <= width, "集中力位置超出板面")
        i = min(int(x/span), bays-1)
        frac = min(1., max(0., x/span-i))
        for k, reaction in ((i, force*(1-frac)), (i+1, force*frac)):
            loads[f"P{k+1}-1"] += reaction*(1-y/width)
            loads[f"P{k+1}-{len(rows)}"] += reaction*y/width
            extra_m[k] += reaction*y*(width-y)/width
        point_steps.append(f"F{idx} = {force:g} kN，纵向分配 {1-frac:.5g} / {frac:.5g}，横向分配 {1-y/width:.5g} / {y/width:.5g}")
        plan.line("MARK", x-radius, y-radius, x+radius, y+radius, f"F{idx}")
        total += force
    require(math.isclose(sum(loads.values()), total), "支反力与总荷载不平衡")
    control = max(loads, key=loads.get)
    n = loads[control]
    # 横梁简支，跨中下挂梁的附加集中力仅由共柱横梁承担。
    moment = max((span/2 if i in (0, bays) else span)*(q*width**2/8 + (line*width/4 if shared else 0))
                 + extra_m[i] for i in range(bays+1))
    if continuous:
        moment = detail["cross_peak_kNm"]
    pressure = q + (d-slab)*density if beam else q
    stress = pressure*(pitch*1000)**2/8 / (1000*thick**2/6)
    delta = 5*pressure*(pitch*1000)**4/(384*elastic*(1000*thick**3/12))
    mode = "共柱" if shared else ("分柱" if beam else "板模")
    checks = [check_le("面板弯应力", stress, strength, "MPa"), check_le("面板挠度", delta, limit, "mm"),
              check_le("横梁弯矩", moment, mcap, "kN·m"), check_le("控制立杆 "+control, n, cap, "kN"),
              check_le("基底压力", n/area, soil, "kPa")]
    steps = [f"板面荷载 q = {slab:g} × {density:g} + {p['surface_kPa']:g} = {q:g} kPa",
             f"附加梁线载 w = {b:g} × ({d:g} − {slab:g}) × {density:g} = {line:g} kN/m" if beam else "无下挂梁",
             f"每米面板 σ = qmax L² / (8W) = {stress:.5g} MPa，δ = 5qmax L⁴ / (384EI) = {delta:.5g} mm",
             *point_steps,
             "横梁弯矩上界 = qaB²/8" + (" + waB/4" if shared else "") + (" + ΣPab/B" if points else "") + f" = {moment:.6g} kN·m",
             f"ΣR = {sum(loads.values()):.6g} kN，总荷载 = {total:.6g} kN",
             f"{control} 控制，基压 = {n:.6g} / {area:g} = {n/area:.6g} kPa"]
    plan.notes = [f"{SUPPORT[number]} · {mode}", f"{bays} 跨 × {span:g} m，宽 {width:g} m", f"立杆 {len(loads)} 根，控制 {control}"]
    cut.notes = [f"板厚 {slab:g} m", f"梁宽 {b:g} m，高 {d:g} m" if beam else "板下双排", f"最大轴力 {n:.4f} kN"]
    elev.notes = [f"支撑高度 {h:g} m", f"标准步距 {step:g} m"]
    if "bearing_reference" in p:
        detail.update(bearing_factor=kc,adjusted_capacity_kPa=capacity)
        plan.notes.append(f"地基系数 {kc:g}，折减后 {capacity:g} kPa")
        steps.append(note)
    if "open_frame_wind" in p:
        wind=p["open_frame_wind"]
        phi,mu,wk=open_frame_wind(wind,step,span)
        detail.update(wind_shielding=phi,wind_shape=mu,wind_standard_kPa=wk)
        steps.append(f"随包表 5.2.7，敞开 {wind['type']} 型，纵向迎风面步距 {step:g} m，纵距 {span:g} m，φ={phi:g}，μst=1.2φ={mu:g}，wk=w0 μz μst={wk:.6g} kPa。仅核单排架风压，未计入竖向反力。")
        elev.notes.append(f"敞开架 φ={phi:g}，wk={wk:.6g} kPa，组合待核")
    hazard = run_calculation("safety.hazardous_classifier", {
        "category": "formwork", "formwork_height_m": h, "formwork_span_m": span*bays,
        "total_load_kN_per_m2": q, "concentrated_load_kN_per_m": line+q*b,
    })
    if continuous:
        checks.append(check_le("纵向合并条带弯矩", detail["longitudinal_peak_kNm"],
                               positive(p, "longitudinal_limit_kNm"), "kN·m"))
        steps[3:4] = ["等刚度三弯矩法，端矩为零，内支座方程 aM左 + 2(a+b)M中 + bM右 = −q(a³+b³)/4",
                      "逐跨左反力 qL/2 + (M右 − M左)/L，纵向分担长度 m " +
                      "、".join(f"{v:.5g}" for v in detail["longitudinal_tributary_m"]),
                      f"横梁控制弯矩 {moment:.6g} kN·m，纵向条带 {detail['longitudinal_peak_kNm']:.6g} kN·m"]
        cut.notes.append("横距起点为左侧板柱，偏距单位 mm")
        for i, y in enumerate(rows):
            steps.append(f"第 {i+1} 排，y = {y*1000:g} mm，支反力 kN " +
                         "、".join(f"{loads[f'P{k+1}-{i+1}']:.5g}" for k in range(bays+1)))
        cut.notes.extend(" / ".join(f"{v*1000:g}" for v in rows[j:j+4]) for j in range(0,len(rows),4))
        plan.notes.append("纵梁连续，立杆沿横向递增编号")
    if number == 26:
        detail.update(beam_only_kN=span*bays*line, slab_only_kN=total-span*bays*line)
        separate = math.fsum(loads[f"P{i+1}-{j+1}"] for i in range(bays+1) for j in range(1,len(rows)-1))
        require(math.isclose(separate, detail["beam_only_kN"], abs_tol=1e-9), "分柱梁载传至板柱")
        steps.append(f"手册第 313 页，梁底柱独立承受下挂梁增量 {separate:.6g} kN，板柱 {total-separate:.6g} kN。板厚重叠区归属待核。")
        cut.notes.append("梁底柱独立传力，支座构造待核")
    if "top_step_m" in p:
        checks.append(check_le("随包手册托座悬臂长度", overhang*1000, 650, "mm"))
        steps.append(f"随包手册第 283、312–313 页，顶层水平杆标高 {h:g} − {overhang:g} = {top:g} m，下一道 {top-top_step:g} m。旧版依据适用性待核。")
        elev.notes.extend([f"顶层步距 {top_step:g} m", f"托座悬臂 {overhang*1000:g} mm"])
    if number == 41:
        frame_layout(p,checks,steps,detail,plan)
    if number == 38 and "post_grade" in p:
        grade = p["post_grade"]
        require(grade in ("Q235", "Q345"), "手册碗扣板模仅列 Q235、Q345")
        hmax, spacing, modulus = (1.8,1.5,.6) if grade == "Q235" else (2.,1.8,.5)
        checks.extend([check_le("手册碗扣步距", step, hmax, "m"),
                       check_le("手册碗扣纵距", span, spacing, "m"),
                       check_le("手册碗扣横距", width, spacing, "m")])
        detail["node_pitch_m"] = modulus
        steps.append(f"手册第 281–282 页，{grade} 板模，节点模数 {modulus:g} m，步距限值 {hmax:g} m，纵横距限值 {spacing:g} m。适用性待核。")
        elev.notes.append(f"{grade} 节点模数 {modulus:g} m")
    if number == 39:
        checks.extend([check_le("手册建议步距", step, 2., "m"),
                       check_le("手册建议纵距", span, 1.5, "m"),
                       check_le("手册建议横距", max(b-a for a,b in zip(rows,rows[1:])), 1.5, "m")])
        steps.append("随包手册第 283 页盘扣板模建议值，引用旧版规程，当前项目适用性待核。")
    steps.extend(hazard.assumptions)
    result = CalcResult("safety.shoring_strip", "safety", SUPPORT[number]+mode+"支撑分带试算",
                        ["条带力学试算，模板与支架适用标准及条款待核"],
                        ["纵向等刚度连续，板荷载按横梁实际支点分配。梁荷载传至中心柱或两侧简支点。面板简支。" if continuous
                         else "单条带、中央梁、对称静载，各跨简支。面板按一米宽计算。",
                         "输入为同组合荷载及对应承载限值。体系节点、整体稳定与下层楼盖须另核。",
                         "板面集中力按双向简支分配到四角，分柱时不分给梁底柱。局部冲切、面板点载和危大集中设备工况另核。"],
                        p, {"post_kN": loads, "total_kN": total, "control": control, "beam_line_kN_m": line,
                            "hazard_screen": hazard.results["verdict"], **detail,
                            "pending_items": ["体系构造、荷载组合与承载限值依据待核"]}, checks)
    return Study(result, [plan, elev, cut], steps, {"posts": len(loads), "slab_area_m2": span*bays*width})
