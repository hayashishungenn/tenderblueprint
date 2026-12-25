import math

from .base import CalcResult, non_negative, positive, ranged, reject_unknown, req_int
from .site_models import Sheet, Study, check_le, require, values


NAMES = {
    "PM01-001": "公共·连墙连接",
    "PM01-002": "公共·楼板承架",
    "PM01-003": "公共·梁配筋复验",
    "PM01-004": "落地·扣件",
    "PM01-005": "落地·门架",
    "PM01-006": "落地·双排外竹",
    "PM01-007": "落地·碗扣",
    "PM01-008": "落地·木架",
    "PM01-009": "落地·盘扣",
    "PM01-010": "落地·多排架",
    "PM01-011": "吊篮·女儿墙夹持",
    "PM01-012": "吊篮·常规悬挂",
    "PM01-013": "吊篮·前支点搁置",
    "PM01-014": "吊篮·前梁延伸",
    "PM01-015": "吊篮·加高悬挂",
    "PM01-016": "吊篮·刚接固定",
    "PM01-017": "吊篮·后部绑扎",
    "PM01-018": "吊篮·后部绳拉",
    "PM01-019": "悬挑·钢管三角架",
    "PM01-020": "悬挑·阳角整体受力",
    "PM01-021": "悬挑·多排无联梁",
    "PM01-022": "悬挑·多排带联梁",
    "PM01-023": "悬挑·型钢配扣件",
    "PM01-024": "悬挑·型钢配碗扣",
    "PM01-025": "悬挑·型钢配门架",
    "PM01-026": "悬挑·型钢配盘扣",
    "PM01-027": "悬挑·主梁搁置",
    "PM01-028": "花篮螺栓·扣件架",
    "PM01-029": "花篮螺栓·碗扣架",
    "PM01-030": "花篮螺栓·盘扣架",
    "PM01-031": "花篮螺栓·转角整体",
    "PM01-032": "花篮螺栓·门架",
    "PM01-033": "花篮螺栓·多排无联梁",
    "PM01-034": "花篮螺栓·多排有联梁",
    "PM01-035": "花篮螺栓·搁置梁",
    "PM01-036": "工具式·导轨附升",
    "PM01-037": "工具式·全钢附升",
    "PM01-038": "工具式·三角外挂",
    "PM01-039": "平台·盘扣操作",
    "PM01-040": "平台·盘扣卸料",
    "PM01-041": "平台·钢管落地卸料",
    "PM01-042": "平台·悬挑型钢卸料",
    "PM01-043": "平台·升降机卸料",
    "PM01-044": "平台·升降机盘扣卸料",
    "PM01-045": "平台·满堂作业",
    "PM01-046": "平台·满堂支撑",
    "PM01-047": "平台·移动扣件",
    "PM01-048": "平台·移动盘扣",
    "PM01-049": "平台·移动门架",
    "PM01-050": "平台·临边栏杆",
    "PM01-051": "平台·井道作业",
    "PM01-052": "平台·电梯井三角钢台",
    "PM01-053": "防护·常规棚",
    "PM01-054": "防护·斜道",
    "PM01-055": "防护·挑棚",
    "PM01-056": "防护·型钢挑棚",
    "PM02-001": "公共·危大判别",
    "PM02-002": "公共·悬挑支承",
    "PM02-003": "公共·跨空支承",
    "PM02-004": "顶板·汽吊作业无回顶",
    "PM02-005": "顶板·汽吊作业带回顶",
    "PM02-006": "顶板·汽吊行驶无回顶",
    "PM02-007": "顶板·汽吊行驶带回顶",
    "PM02-008": "顶板·货车无回顶",
    "PM02-009": "顶板·货车带回顶",
    "PM02-010": "顶板·堆场无回顶",
    "PM02-011": "顶板·堆场带回顶",
    "PM02-012": "铝模·墙面",
    "PM02-013": "铝模·独立板撑",
    "PM02-014": "铝模·独立梁撑",
    "PM02-015": "铝模·梁侧",
    "PM02-016": "后浇带·单肢型钢回顶",
    "PM02-017": "后浇带·格构回顶",
    "PM02-018": "后浇带·混凝土柱回顶",
    "PM02-019": "梁模·扣件共柱",
    "PM02-020": "梁模·扣件分柱",
    "PM02-021": "梁模·扣件组合钢模",
    "PM02-022": "梁模·扣件斜杆",
    "PM02-023": "梁模·碗扣共柱",
    "PM02-024": "梁模·碗扣分柱",
    "PM02-025": "梁模·盘扣共柱",
    "PM02-026": "梁模·盘扣分柱",
    "PM02-027": "梁模·盘扣搁置横梁",
    "PM02-028": "梁模·轮扣共柱",
    "PM02-029": "梁模·轮扣分柱",
    "PM02-030": "梁模·普通门架",
    "PM02-031": "梁模·重型门架",
    "PM02-032": "梁模·木撑",
    "PM02-033": "梁模·扣件主次梁交汇",
    "PM02-034": "梁模·吊模",
    "PM02-035": "梁模·梁侧",
    "PM02-036": "板模·扣件",
    "PM02-037": "板模·扣件组合钢模",
    "PM02-038": "板模·碗扣",
    "PM02-039": "板模·盘扣",
    "PM02-040": "板模·轮扣",
    "PM02-041": "板模·门架",
    "PM02-042": "板模·重型门架",
    "PM02-043": "板模·工具式",
    "PM02-044": "板模·木撑",
    "PM02-045": "柱模·无对拉",
    "PM02-046": "柱模·有对拉",
    "PM02-047": "柱模·变间距",
    "PM02-048": "柱模·圆截面",
    "PM02-049": "墙模·木面板",
    "PM02-050": "墙模·组合钢面板",
    "PM02-051": "墙模·单侧支承",
    "PM02-052": "墙模·变间距",
    "PM02-053": "墙模·大模",
    "PM02-054": "叠合板·扣件支架",
    "PM02-055": "叠合板·碗扣支架",
    "PM02-056": "叠合板·盘扣支架",
    "PM02-057": "叠合板·轮扣支架",
    "PM02-058": "叠合板·独立支顶",
    "PM02-059": "门洞·钢管架柱",
    "PM02-060": "门洞·型钢柱",
    "PM02-061": "门洞·格构柱",
    "PM02-062": "楼盖·一般层",
    "PM02-063": "楼盖·标准层",
    "PM02-064": "公共·地下室临时支撑",
}


def _study(cid, p, sheets, checks, steps, results, scope, quantities=None):
    results["pending_items"] = ["仅校核所列构件，完整体系和连接构造待核"]
    return Study(CalcResult("safety."+cid.lower().replace("-", "_"), "safety", NAMES[cid]+"分项试算",
                            ["静力平衡及输入承载限值，标准条款和取值待核"],
                            [scope, "输入须为同一组合的作用与限值，仅供分项复核。"],
                            p, results, checks), sheets, steps, quantities or {})


def _segments(p, name, total):
    data = p.get(name)
    require(isinstance(data, list) and 1 <= len(data) <= 80, f"{name} 应为 1–80 段")
    out = [positive({"v": item}, "v") for item in data]
    require(math.isclose(sum(out), total, abs_tol=1e-8), f"{name} 分段合计与总长不符")
    return out


def floor(cid, p, n):
    back = n in {5, 7, 9, 11, 64}
    moving = n in {6, 7, 8, 9}
    stack = n in {10, 11}
    keys = {"length_m", "width_m", "slab_mm", "slab_limit_kPa", "punch_limit_kN", "slab_strip"}
    if back:
        keys.add("lower_floors")
    keys |= {"stack_kPa"} if stack else {"reaction_kN"}
    if back:
        keys |= {"post_count", "post_limit_kN", "post_share", "slab_stiffness_kN_m", "post_stiffness_kN_m"}
    if moving:
        keys.add("dynamic_factor")
    reject_unknown(p, keys)
    a, b, t, allow, punch = values(p, "length_m", "width_m", "slab_mm", "slab_limit_kPa", "punch_limit_kN")
    factor = ranged(p, "dynamic_factor", 1, 10) if moving else 1
    total = a*b*positive(p, "stack_kPa") if stack else positive(p, "reaction_kN")*factor
    share = 0.
    if back:
        if "post_share" in p:
            require(not {"slab_stiffness_kN_m", "post_stiffness_kN_m"}.intersection(p), "分担率与刚度分配互斥")
            share = ranged(p, "post_share", 0, 1)
        else:
            slab_k, post_k = values(p, "slab_stiffness_kN_m", "post_stiffness_kN_m")
            combined = req_int(p, "post_count", 1, 100)*post_k
            share = combined/(combined+slab_k)
    residual = total*(1-share)
    pressure = residual/(a*b)
    plan, section = Sheet("荷载扩散面"), Sheet("楼板受荷剖面")
    plan.box("SLAB", a, b)
    section.box("SLAB", a, t/1000)
    plan.notes = [f"作用合力 {total:.5g} kN", f"板承担 {residual:.5g} kN"]
    checks = [check_le("板面压力", pressure, allow, "kPa"), check_le("局部合力", residual, punch, "kN")]
    steps = [f"动载系数 {factor:g}，作用面积 = {a:g} × {b:g} m²",
             f"q = {total:.6g} × (1 − {share:g}) / {a*b:.6g} = {pressure:.6g} kPa"]
    count = 0
    if back:
        require(0 < share < 1, "回顶分担率须介于 0 与 1 之间")
        count = req_int(p, "post_count", 1, 100)
        load = total*share/count
        checks.append(check_le("回顶杆轴力", load, positive(p, "post_limit_kN"), "kN"))
        for i in range(count):
            x = a*(i+.5)/count
            section.line("POST", x, 0, x, -t/1000, f"P{i+1}")
        steps.append(f"回顶单杆 = {total:.5g} × {share:g} / {count} = {load:.5g} kN")
    section.notes = [f"板厚 {t:g} mm", "杆端只示意支点，非杆长"]
    results = {"slab_kN": residual, "post_total_kN": total*share}
    sheets = [plan, section]
    if "slab_strip" in p:
        strip = p["slab_strip"]
        fields = ("span_m", "moment_limit_kNm", "shear_limit_kN", "EI_kNm2", "deflection_limit_mm")
        reject_unknown(strip, set(fields))
        length, mcap, vcap, ei, dcap = values(strip, *fields)
        require(length >= a, "居中作用带长度超过板跨")
        moment = residual*(2*length-a)/8
        shear = residual/2
        delta = residual*(8*length**3-4*length*a*a+a**3)/(384*ei)*1000
        results["strip"] = dict(moment_kNm=moment, shear_kN=shear, deflection_mm=delta)
        checks.extend([check_le("板带弯矩", moment, mcap, "kN·m"),
                       check_le("板带剪力", shear, vcap, "kN"),
                       check_le("板带挠度", delta, dcap, "mm")])
        steps.extend([f"宽 {b:g} m 单向简支板带，跨中对称分布，带长 a={a:g} m，跨长 L={length:g} m。",
                      f"M=P(2L−a)/8={moment:.6g} kN·m，V=P/2={shear:.6g} kN",
                      f"δ=P(8L³−4La²+a³)/(384EI)={delta:.6g} mm"])
        diagram = Sheet("简支板带作用范围")
        diagram.box("SLAB", length, t/1000)
        diagram.box("LOAD", a, t/1000, (length-a)/2, t/1000)
        diagram.notes = [f"居中荷载 {residual:.5g} kN", f"两端各 {shear:.5g} kN"]
        sheets.append(diagram)
    if "lower_floors" in p:
        levels = p["lower_floors"]
        require(isinstance(levels, list) and 1 <= len(levels) <= 20, "下层楼板应为 1–20 层")
        stack_view = Sheet("逐层回顶分担")
        z, incoming = 0., total*share
        floors = []
        for i, level in enumerate(levels, 1):
            terminal = i == len(levels)
            fields = {"storey_m", "slab_capacity_kN"}
            if not terminal:
                fields.update({"post_count", "post_share", "post_limit_kN"})
            reject_unknown(level, fields)
            height, capacity = values(level, "storey_m", "slab_capacity_kN")
            stack_view.line("SLAB", 0, z, a, z, f"L{i-1}")
            for j in range(count):
                x = a*(j+.5)/count
                stack_view.line("POST", x, z, x, z-height, f"L{i}P{j+1}")
            z -= height
            transfer = 0.
            if not terminal:
                count = req_int(level, "post_count", 1, 100)
                fraction = ranged(level, "post_share", 0, 1)
                require(0 < fraction < 1, "中间层分担率须介于 0 与 1 之间")
                transfer = incoming*fraction
                checks.append(check_le(f"下层 {i} 回顶杆", transfer/count, positive(level, "post_limit_kN"), "kN"))
            carried = incoming-transfer
            checks.append(check_le(f"下层 {i} 板增量", carried, capacity, "kN"))
            floors.append(dict(incoming_kN=incoming, slab_kN=carried, transfer_kN=transfer))
            steps.append(f"下层 {i} 传入 {incoming:.6g} kN，板承担 {carried:.6g} kN，向下传 {transfer:.6g} kN")
            incoming = transfer
        stack_view.line("SLAB", 0, z, a, z, f"L{len(levels)}")
        stack_view.notes = ["仅附加作用，分担比由输入给定", f"末层承担 {carried:.5g} kN"]
        sheets.append(stack_view)
        results["lower_floors"] = floors
    return _study(cid, p, sheets, checks, steps, results,
                  "局部扩散面法。分担率由输入指定或按并联同位移 nK杆/(K板+nK杆) 计算。冲切周长及整车轮组另核。",
                  {"post_count": count})


def panel(cid, p, n):
    circular = n == 48
    one_side = n == 51
    varying = n in (47, 52)
    keys = {"width_m", "height_m", "pressure_kPa", "panel_capacity_kNm_m", "connection_kN"}
    keys.add("segments_m" if varying else "rows")
    if one_side:
        keys.add("anchor_arm_m")
    reject_unknown(p, keys)
    w, h, q, cap, conn = values(p, "width_m", "height_m", "pressure_kPa", "panel_capacity_kNm_m", "connection_kN")
    if varying:
        intervals = _segments(p, "segments_m", h)
    else:
        rows = req_int(p, "rows", 1, 60)
        intervals = [h/rows]*rows
    elev = Sheet("面板及支承分段")
    elev.box("FRAME", w, h)
    sheets = [elev]
    if circular:
        plan = Sheet("圆柱箍截面")
        points = [(w/2*math.cos(i*math.pi/40), w/2*math.sin(i*math.pi/40)) for i in range(81)]
        for a, b in zip(points, points[1:]):
            plan.line("FRAME", *a, *b)
        plan.notes = [f"直径 {w:g} m"]
        sheets.append(plan)
    loads, checks, steps = [], [], []
    supports = [0.]*(len(intervals)+1)
    z = 0.
    for i, gap in enumerate(intervals, 1):
        m = q*gap**2/8
        z += gap
        elev.line("TIE", 0, z, w, z, f"R{i}")
        force = q*gap*w/(2 if circular else 1)
        loads.append(force)
        supports[i-1] += force/2
        supports[i] += force/2
        checks += [check_le(f"R{i} 面板弯矩", m, cap, "kN·m/m"),
                   check_le(f"R{i} "+("环箍拉力" if circular else "分带反力"), force, conn, "kN")]
        steps.append(f"R{i} 高 {gap:g} m，M = qh²/8 = {m:.5g} kN·m/m，分带作用 {force:.5g} kN")
    if not circular:
        require(math.isclose(sum(supports),q*w*h), "支点与侧压合力失衡")
        elev.line("TIE",0,0,w,0,"R0")
        for i, reaction in enumerate(supports):
            checks.append(check_le(f"R{i} 相邻分带合成反力", reaction, conn, "kN"))
            steps.append(f"R{i} 左右相邻分带各传一半，支点反力 {reaction:.6g} kN")
    if one_side:
        arm = positive(p, "anchor_arm_m")
        elev.line("STRUT", w, h, w+arm, 0)
        checks.append(check_le("底部锚固拉力", q*w*h*h/(2*arm), conn, "kN"))
        steps.append(f"底部抗倾覆拉力 = qBH²/(2a) = {q*w*h*h/(2*arm):.5g} kN")
    elev.notes = [f"侧压力包络 {q:g} kPa", f"分段 {len(intervals)}，最大间距 {max(intervals):g} m"]
    return _study(cid, p, sheets, checks, steps, {"strip_force_kN": loads, "support_kN": [] if circular else supports},
                  "给定均布侧压包络。圆柱按薄环拉力 qDh/2，其余按每带总反力 qBh，面板取简支条带。")


def vertical_load_limit(cid, data, span, line):
    require(isinstance(data,dict),"竖向荷载表须为参数对象")
    cantilever=cid=="PM02-002"
    keys={"tube_mm","wall_mm","pitch_m","load_width_m","direct","includes_self_weight"}
    reject_unknown(data,keys if cantilever else keys|{"truss_height_m"})
    require(data.get("direct") is True and data.get("includes_self_weight") is True,
            "限杆件直接传力，线荷载须含支架自重")
    diameter,wall,pitch,width=values(data,"tube_mm","wall_mm","pitch_m","load_width_m")
    require(diameter==48 and wall==3.5,"附录 C 限 Φ48×3.5 钢管")
    if cantilever:
        table={2.4:(40,22,14),4.8:(20,11,7)}.get(span)
    else:
        h=positive(data,"truss_height_m")
        table={(4.8,1.2):(17,7),(4.8,2.4):(29,11,6),
               (7.2,2.4):(20,7),(7.2,3.6):(30,12,5),(7.2,4.8):(42,16,7),
               (9.6,3.6):(24,10),(9.6,4.8):(30,11,5),(9.6,6.):(38,14,7)}.get((span,h))
    pitches=(.6,.9,1.2)
    require(table and pitch in pitches[:len(table)],"随包表无此跨度、高度或等距网格，禁止插值")
    return line/width,table[pitches.index(pitch)]


def bridge(cid, p, n):
    prop = n in (16, 17, 18)
    overhang = n == 2
    keys = {"span_m", "line_kN_m", "post_limit_kN", "height_m", "moment_limit_kNm"}
    if n in (59, 60, 61):
        keys.add("clearance_m")
    if cid in ("PM02-002","PM02-003"):
        keys.add("vertical_load_table")
    if cid == "PM02-030":
        keys.update({"frame_width_m","frame_clear_m","frame_span_m"})
    if n == 33:
        keys.add("secondary_reaction_kN")
    if n == 22:
        keys.add("inclination_deg")
    if "section_modulus_cm3" in p:
        keys.update({"section_modulus_cm3","inertia_cm4","elastic_MPa","strength_MPa","deflection_limit_mm"})
    reject_unknown(p, keys)
    l, q, cap, h, mlim = values(p, "span_m", "line_kN_m", "post_limit_kN", "height_m", "moment_limit_kNm")
    point = positive(p, "secondary_reaction_kN") if n == 33 else 0
    angle = ranged(p, "inclination_deg", 0.01, 75) if n == 22 else 0
    s = Sheet("支承立面与跨中荷载")
    s.line("BEAM", 0, h, l, h)
    positions = [0] if overhang else ([l/2] if prop else [0, l])
    for x in positions:
        s.line("POST", x, h, x+h*math.tan(math.radians(angle)), 0)
    moment = q*l*l/(2 if overhang else 8) + point*l/4
    axial = (q*l+point)/len(positions)/math.cos(math.radians(angle))
    checks = [check_le("支点轴力", axial, cap, "kN"), check_le("梁弯矩幅值", moment, mlim, "kN·m")]
    if "clearance_m" in keys:
        checks.append(check_le("通行净空要求", positive(p, "clearance_m"), h, "m"))
    shear = (q*l+point)/(1 if overhang else 2)
    if "section_modulus_cm3" in p:
        section, inertia, elastic, strength, deflection = values(p, "section_modulus_cm3","inertia_cm4",
                                                               "elastic_MPa","strength_MPa","deflection_limit_mm")
        span = l*1000/(2 if prop else 1)
        delta = (q*span**4/(8 if overhang or prop else 384/5)+point*1000*span**3/48)/(elastic*inertia*1e4)
        checks.extend([check_le("梁截面正应力",moment*1000/section,strength,"MPa"),
                       check_le("梁挠度",delta,deflection,"mm")])
    s.notes = [f"净高 {h:g} m", f"控制弯矩 {moment:.5g} kN·m", f"单支点 {axial:.5g} kN",f"最大剪力 {shear:.5g} kN"]
    extra_steps,detail=[],{}
    if "vertical_load_table" in p:
        pressure,limit=vertical_load_limit(cid,p["vertical_load_table"],l,q)
        table="C-1" if overhang else "C-2"
        checks.append(check_le("随包表竖向荷载",pressure,limit,"kPa"))
        detail.update(vertical_load_kPa=pressure,vertical_limit_kPa=limit)
        extra_steps.append(f"随包 JGJ 300-2013 表 {table}，等距网格、直接传力，含自重线荷载除以分担宽度为 {pressure:.6g} kPa，限值 {limit:g} kPa。项目适用性待核。")
        s.notes.append(f"表 {table}，竖向荷载 {pressure:.5g} kPa，限值 {limit:g} kPa")
    if cid == "PM02-030":
        from .site_models import frame_layout
        frame_layout(p,checks,extra_steps,detail,s)
    return _study(cid, p, [s], checks, extra_steps+[f"支承合力 = {q:g} × {l:g} + {point:g} = {q*l+point:g} kN",
                  f"轴力 = ΣF / ({len(positions)} cos θ) = {axial:.6g} kN",
                  f"M = qL²/{2 if overhang else 8} + PL/4 = {moment:.6g} kN·m"],
                  {**detail,"axial_kN": axial, "moment_kNm": moment, "shear_kN": shear},
                  "居中单柱双侧等悬臂" if prop else ("单侧悬臂" if overhang else "两端简支，集中力位于跨中"))


def rack(cid, p, n):
    mobile = 47 <= n <= 49
    ramp = n == 54
    keys = {"length_m", "width_m", "height_m", "spacing_m", "post_capacity_kN",
            "area_load_kPa", "horizontal_kN", "dead_kN"}
    if mobile:
        keys.add("wheel_limit_kN")
    if n == 10:
        keys.add("rows")
    reject_unknown(p, keys)
    l, b, h, step, cap, q, dead = values(p, "length_m", "width_m", "height_m", "spacing_m",
                                       "post_capacity_kN", "area_load_kPa", "dead_kN")
    lateral = non_negative(p, "horizontal_kN")
    rows = req_int(p, "rows", 3, 30) if n == 10 else 2
    bays = math.ceil(l/step)
    require(1 <= bays <= 60, "纵向跨数超限")
    plan, elev = Sheet("平台支点平面"), Sheet("平台纵剖面")
    plan.box("FRAME", l, b)
    span = l/bays
    total = dead+q*l*b
    loads = {}
    for i in range(bays+1):
        x = span*i
        elev.line("POST", x, 0, x, h*x/l if ramp else h)
        plan.line("FRAME", x, 0, x, b)
        for j in range(rows):
            y = b*j/(rows-1)
            key = f"P{i+1}-{j+1}"
            plan.line("MARK", x, y, x, y+span*.03, key)
            loads[key] = total/bays/(rows-1) * (.5 if i in (0, bays) else 1) * (.5 if j in (0, rows-1) else 1)
    elev.line("BEAM", 0, 0 if ramp else h, l, h)
    require(math.isclose(sum(loads.values()),total), "平台竖向反力失衡")
    maximum = max(loads.values())
    # 各排等刚度，沿纵向按端跨、内跨的分担长度分配横向倾覆矩。
    inertia = sum((b*j/(rows-1)-b/2)**2 for j in range(rows))
    combined = {}
    for i in range(bays+1):
        factor = (.5 if i in (0,bays) else 1)/bays
        for j in range(rows):
            key = f"P{i+1}-{j+1}"
            combined[key] = loads[key] + factor*lateral*h*(b*j/(rows-1)-b/2)/inertia
    require(math.isclose(sum(combined.values()),total), "组合反力失衡")
    checks = [check_le("竖向分担轴力", maximum, cap, "kN"),
              check_le("横向倾覆力矩", lateral*h, dead*b/2, "kN·m")]
    if mobile:
        checks.append(check_le("轮下组合反力", max(combined.values()), positive(p, "wheel_limit_kN"), "kN"))
    checks.append(check_le("水平作用组合轴力", max(combined.values()), cap, "kN"))
    plan.notes.append(f"组合最大 {max(combined.values()):.4g} kN")
    elev.notes.append(f"水平作用 {lateral:.5g} kN，组合最小 {min(combined.values()):.5g} kN")
    plan.notes.extend([f"{rows} 排 × {bays} 跨", f"平均跨长 {span:g} m"])
    elev.notes.extend([f"高度 {h:g} m", f"分担最大值 {maximum:.5g} kN"])
    return _study(cid, p, [plan, elev], checks, [f"ΣN = G + qLB = {total:.6g} kN",
                  f"倾覆矩 = {lateral:g} × {h:g}，自重恢复矩 = {dead:g} × {b:g} / 2"],
                  {"post_kN": loads, "combined_post_kN": combined, "vertical_kN": total},
                  "按水平投影分配竖向作用。组合反力按等刚度排架 ΔN = M y / Σy² 分配，抗倾覆仅计自重。负反力表示脱空，须另验锚固。",
                  {"supports": len(loads)})


def bracket(cid, p, n):
    basket = 11 <= n <= 18
    tie = 28 <= n <= 35 or n in (18, 19, 38, 52)
    linking = n in (22, 34)
    keys = {"projection_m", "support_arm_m", "moment_limit_kNm", "connection_limit_kN",
            "loads", "self_kN_m", "support_limit_kN"}
    if tie:
        keys.add("tie_rise_m")
        if n != 31:
            keys.add("elastic_tie")
    if linking:
        keys.add("linked_reaction_kN")
    if n in (20, 31):
        keys.add("corner_angle_deg")
    if basket:
        keys.add("rope_limit_kN")
    if n in (36, 37):
        keys.add("lift_factor")
    reject_unknown(p, keys)
    length, arm, cap, anch = values(p, "projection_m", "support_arm_m", "moment_limit_kNm", "connection_limit_kN")
    q = non_negative(p, "self_kN_m")
    factor = positive(p, "lift_factor") if n in (36, 37) else 1
    require(factor >= 1, "提升系数不得低于 1")
    s = Sheet("外伸构件与支点")
    s.line("BEAM", -arm, 0, length, 0)
    s.line("WALL", 0, 0, 0, -length/5)
    loads = p["loads"]
    require(isinstance(loads, list) and 1 <= len(loads) <= 60, "荷载点数量需为 1–60")
    if n in (21, 22, 33, 34):
        require(len(loads) >= 2, "多排须给出各排反力")
    force, moment = q*length, q*length*length/2
    checks, steps = [], [f"自重力矩 = {q:g} × {length:g}² / 2 = {moment:.6g} kN·m"]
    for j, item in enumerate(loads, 1):
        reject_unknown(item, {"x_m", "force_kN"})
        x, v = values(item, "x_m", "force_kN")
        require(x <= length, "荷载点超出悬挑段")
        v *= factor
        force += v
        moment += x*v
        s.line("LOAD", x, 0, x, length/6, f"F{j}")
        steps.append(f"F{j} 力矩 = {x:g} × {v:.6g} = {x*v:.6g} kN·m")
        if basket:
            checks.append(check_le(f"吊点 {j} 竖向绳力", v, positive(p, "rope_limit_kN"), "kN"))
    if linking:
        linked = positive(p, "linked_reaction_kN")
        moment += linked*length
        force += linked
        steps.append(f"端部联梁传力 {linked:g} kN")
    if n in (20, 31):
        angle = math.radians(ranged(p, "corner_angle_deg", 1, 179))
        steps.append(f"对称两臂合成力矩 = 2M cos(θ/2)，夹角 {p['corner_angle_deg']}°")
        moment *= 2*math.cos(angle/2)
        force *= 2
    elastic = {}
    if tie:
        rise = positive(p, "tie_rise_m")
        s.line("TIE", length, 0, 0, rise)
        diagonal = math.hypot(length, rise)
        if "elastic_tie" in p:
            fields = ("EI_kNm2", "EA_kN", "deflection_limit_mm", "anchor_limit_kN")
            reject_unknown(p["elastic_tie"], set(fields))
            ei, ea, limit, anchor = values(p["elastic_tie"], *fields)
            tip = q*length**4/(8*ei)
            for item in loads:
                a = item["x_m"]
                tip += factor*item["force_kN"]*a*a*(3*length-a)/(6*ei)
            if linking:
                tip += linked*length**3/(3*ei)
            stiffness = ea/diagonal*(rise/diagonal)**2
            movement = tip/(1+stiffness*length**3/(3*ei))
            vertical = stiffness*movement
            connection = vertical*diagonal/rise
            root = moment-vertical*length
            elastic.update(tip_mm=movement*1000, root_kNm=root, anchor_kN=root/arm,
                           tie_vertical_kN=vertical)
            checks.extend([check_le("挑端位移", movement*1000, limit, "mm"),
                           check_le("固端力偶需求", abs(root/arm), anchor, "kN")])
            steps.extend(["固端梁端竖向弹簧，拉杆无预紧与间隙，忽略梁轴向变形。"
                          "δ₀=qL⁴/(8EI)+ΣPa²(3L−a)/(6EI)，K=EA sin²θ/斜长。",
                          f"δ₀={tip*1000:.6g} mm，K={stiffness:.6g} kN/m，δ=δ₀/(1+KL³/(3EI))={movement*1000:.6g} mm",
                          f"V=Kδ={vertical:.6g} kN，固端剩余矩 M−VL={root:.6g} kN·m，按力臂折算力偶 {root/arm:.6g} kN"])
        else:
            connection = moment/length*diagonal/rise
            steps.append(f"按端部拉结平衡全倾覆矩，T = M/(L sin θ) = {connection:.6g} kN")
    else:
        connection = moment/arm
        steps.append(f"抗倾覆支点反力 = M/a = {connection:.6g} kN")
    checks.extend([check_le("未卸载弯矩包络", moment, cap, "kN·m"),
                   check_le("连接作用", connection, anch, "kN")])
    vertical = elastic.get("tie_vertical_kN", moment/length if tie else -connection)
    horizontal = vertical*length/rise if tie else 0.
    support = force-vertical
    steps.append(f"竖向平衡，支承竖向力 {support:.6g} kN，拉结或锚点竖向力 {vertical:.6g} kN")
    if tie:
        steps.append(f"水平分力 V拉结 L/h = {horizontal:.6g} kN")
    if "support_limit_kN" in p:
        checks.append(check_le("支承合反力", math.hypot(support,horizontal),positive(p,"support_limit_kN"),"kN"))
    s.notes = [f"外伸 {length:g} m", f"作用合力 {force:.5g} kN", f"节点需求 {connection:.5g} kN",
               f"支承竖向 {support:.5g} kN，水平 {horizontal:.5g} kN"]
    return _study(cid, p, [s], checks, steps, {"force_kN": force, "moment_kNm": moment,
                  "connection_kN": connection, "support_vertical_kN": support, "support_horizontal_kN": horizontal, **elastic},
                  "按合成倾覆矩求支点平衡，转角按合力作用平面。连接承载由外部提供，主体与动力另核。")


def wall_tie(cid, p):
    keys = ("tie_horizontal_spacing_m", "tie_spacing_m", "tie_length_m",
            "wind_factor", "connection_limit_kN", "member_limit_kN")
    reject_unknown(p, {*keys, "wind_kPa", "restraint_kN"})
    x, h, arm, factor, connection, member = values(p, *keys)
    wind, restraint = (non_negative(p, k) for k in ("wind_kPa", "restraint_kN"))
    area = x*h
    load = factor*wind*area + restraint
    grid = Sheet("连墙件分担面积")
    grid.box("FRAME", x, h)
    grid.line("TIE", x/2, 0, x/2, h, "T1")
    grid.notes = [f"网格 {x:g} × {h:g} m", f"分担面积 {area:g} m²"]
    node = Sheet("连墙连接节点")
    node.line("WALL", 0, -arm/3, 0, arm/3)
    node.line("TIE", 0, 0, arm, 0, "T1")
    node.line("POST", arm, -arm/3, arm, arm/3)
    node.notes = [f"杆长 {arm:g} m", f"轴力 {load:.6g} kN"]
    return _study(cid, p, [grid, node], [check_le("连接承载", load, connection, "kN"),
                  check_le("杆件轴力", load, member, "kN")],
                  [f"Aw = {x:g} × {h:g} = {area:g} m²",
                   f"N = {factor:g} × {wind:g} × {area:g} + {restraint:g} = {load:.6g} kN"],
                  {"area_m2": area, "axial_kN": load},
                  "独立拉结节点，输入已考虑杆长和连接方式的承载限值，锚固基材及稳定另核。")


def guardrail(cid, p):
    keys = ("spacing_m", "height_m", "rail_limit_kNm", "post_limit_kNm", "anchor_limit_kN", "anchor_arm_m")
    reject_unknown(p, {*keys, "bays", "rail_load_kN_m", "midpoint_kN"})
    span, h, rail_cap, post_cap, anchor_cap, arm = values(p, *keys)
    bays = req_int(p, "bays", 1, 60)
    q = non_negative(p, "rail_load_kN_m")
    point = non_negative(p, "midpoint_kN")
    require(q+point > 0, "须输入栏杆水平荷载")
    rail = q*span**2/8 + point*span/4
    force = (q*span+point)/2
    reactions = [force if i in (0, bays) else 2*force for i in range(bays+1)]
    post = max(reactions)*h
    elevation, node = Sheet("临边栏杆受力立面"), Sheet("立柱底部锚固力偶")
    for i in range(bays+1):
        elevation.line("POST", i*span, 0, i*span, h, f"P{i+1}")
        if i:
            elevation.line("BEAM", (i-1)*span, h, i*span, h, f"R{i}")
    elevation.notes = [f"上杆 {bays} 跨 × {span:g} m", f"柱高 {h:g} m", "荷载垂直图面，下杆构造待核"]
    node.line("BASE", 0, 0, arm, 0)
    node.line("POST", arm/2, 0, arm/2, arm)
    for x in (0, arm):
        node.line("TIE", x, 0, x, -arm/2)
    node.notes = [f"力臂 {arm:g} m", f"拉力 {post/arm:.5g} kN", "仅示意力偶，埋深待核"]
    return _study(cid, p, [elevation, node],
                  [check_le("上杆弯矩", rail, rail_cap, "kN·m"),
                   check_le("立柱根部弯矩", post, post_cap, "kN·m"),
                   check_le("锚固拉力", post/arm, anchor_cap, "kN")],
                  [f"上杆 M = qL²/8 + PL/4 = {rail:.6g} kN·m",
                   f"每跨端反力 = (qL + P)/2 = {force:.6g} kN",
                   f"柱底 M = {max(reactions):.5g} × {h:g} = {post:.6g} kN·m，T = M/a = {post/arm:.6g} kN"],
                  {"post_reaction_kN": reactions, "rail_kNm": rail, "post_kNm": post},
                  "每跨简支上杆同时受均布和跨中水平作用，立柱按悬臂，底部按力偶计算。", {"posts": bays+1})


def component(cid, p):
    n = int(cid[-3:])
    if cid.startswith("PM01"):
        if n == 1:
            return wall_tie(cid, p)
        if n == 50:
            return guardrail(cid, p)
        if n == 2:
            return floor(cid, p, n)
        if n == 3:
            return bridge(cid, p, n)
        if 11 <= n <= 38 or n in (52, 55, 56):
            return bracket(cid, p, n)
        return rack(cid, p, n)
    if 4 <= n <= 11 or n in (62, 63, 64):
        return floor(cid, p, n)
    if n in (15, 35, 45, 47, 48, 50, 51, 52, 53):
        return panel(cid, p, n)
    return bridge(cid, p, n)
