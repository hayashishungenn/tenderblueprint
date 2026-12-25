"""显式坡面试算。x 从坡顶向坡脚递增，z 从坡顶向下为正，按单位厚度计算。"""
import math
from dataclasses import replace

from . import pit_ground as ground
from .base import CalcResult, EngineeringCalcError, check_ge, reject_unknown, req_int


def ensure(valid, msg):
    if not valid:
        raise EngineeringCalcError("invalid_param", msg)


def _balance(rows, method):
    if method in ("planar", "swedish"):
        driving = sum(r["W"]*r["sin"] for r in rows)
        resistance = 0.
        for r in rows:
            projection = r["cos"]**2 if method == "swedish" else 1.
            normal = r["W"]*r["cos"] - r["u"]*r["length"]*projection
            ensure(normal >= -1e-8, "滑段有效法向力为负，须另核水压力和张裂")
            r["resist"] = r["c"]*r["length"] + max(0., normal)*r["tan_phi"]
            r["drive"] = r["W"]*r["sin"]
            resistance += r["resist"]
        ensure(driving > 0, "无正向下滑力")
        return resistance/driving, resistance, driving, 0
    for r in rows:
        r["drive"] = r["W"]*r["sin"] / (r["cos"] if method == "janbu" else 1.)
    driving = sum(r["drive"] for r in rows)
    ensure(driving > 1e-9, "无正向下滑力")
    fs = 1.
    for n in range(1, 201):
        resistance = 0.
        for r in rows:
            m = r["cos"] + r["sin"]*r["tan_phi"]/fs
            ensure(m > 1e-6, "条底倾角使迭代分母非正或过小")
            value = (r["c"]*r["b"] + (r["W"]-r["u"]*r["b"])*r["tan_phi"])/m
            r["resist"] = value / (r["cos"] if method == "janbu" else 1.)
            resistance += r["resist"]
        updated = resistance/driving
        ensure(math.isfinite(updated) and updated > 0, "迭代安全系数无效")
        if abs(updated-fs) < 1e-9*min(1., updated):
            return updated, resistance, driving, n
        fs = updated
    raise EngineeringCalcError("non_convergent", "条分迭代达到 200 次")


def _cuts(points, boundaries, count):
    x0, end = points[0][0], points[-1][0]
    xs = {x0+(end-x0)*i/count for i in range(1, count)}
    xs.update(x for x, _ in points)
    for (x,z),(y,w) in zip(points,points[1:]):
        for depth in boundaries:
            if min(z,w) < depth < max(z,w):
                xs.add(x+(y-x)*(depth-z)/(w-z))
    return sorted(xs)


def _evaluate(method, points, layers, water, q, position, height, run, count, uniform):
    start, finish = points[0], points[-1]
    ensure(start[0] < 0 and start[1] == 0 and abs(finish[0]-run)<1e-8
           and abs(finish[1]-height)<1e-8, "滑面须从坡顶平台入土，终点在坡脚")
    ensure(all(b[0] > a[0] for a,b in zip(points,points[1:])), "滑面 x 坐标须递增")
    boundaries = [layer.bot_m for layer in layers]+[water]
    xs = set(_cuts(points, boundaries, count))
    xs.add(0.)
    xs.update(run*z/height for z in boundaries if 0 < z < height)
    def level(x):
        return water + max(0.,height-water)*max(0.,x/run)

    if water < height:
        xs.update(run*(z-water)/(height-water) for z in boundaries if water < z < height)
        for (x0,z0),(x1,z1) in zip(points,points[1:]):
            for a,b in zip([x0,0.] if x0<0<x1 else [x0], [0.,x1] if x0<0<x1 else [x1]):
                u = ground._interp_polyline(points,a)-level(a)
                v = ground._interp_polyline(points,b)-level(b)
                if u*v < 0:
                    xs.add(a+(b-a)*u/(u-v))
    xs = sorted(xs)
    rows = []
    for left,right in zip(xs,xs[1:]):
        b = right-left
        if b < 1e-10:
            continue
        mid = (right+left)/2
        top = max(0., mid*height/run)
        z0,z1 = [ground._interp_polyline(points, x) for x in (left,right)]
        depth = (z0+z1)/2
        ensure(max(z0,z1) <= layers[-1].bot_m+1e-9 and depth > top
               and min(z0-max(0.,left*height/run),z1-max(0.,right*height/run)) >= -1e-8,
               "滑面越出地表或勘察范围")
        length = math.hypot(b,z1-z0)
        layer = ground._layer_at(layers,depth)
        wt = level(mid)
        soil = ground._sigma_v(depth,wt,layers,0.)-ground._sigma_v(top,wt,layers,0.)
        added = q if position in ("all", "crest" if mid < 0 else "slope") else 0.
        rows.append(dict(x=left, end=right, top=top, base=depth, z0=z0, z1=z1,
                         layer=layer.idx, b=b, length=length, cos=b/length, sin=(z1-z0)/length,
                         W=(soil+added)*b, surcharge=added*b, u=ground.GAMMA_W*max(0.,depth-wt),
                         c=layer.cohesion_kPa, tan_phi=math.tan(math.radians(layer.friction_deg))))
    if uniform:
        # 层界、水位与坡顶只用于分段积分，再按等宽竖条汇总条重及平均水头。
        parts, rows, index = rows, [], 0
        for (left,z0),(right,z1) in zip(points,points[1:]):
            first = index
            while index < len(parts) and parts[index]["end"] <= right+1e-10:
                index += 1
            segment = parts[first:index]
            b, depth = right-left, (z0+z1)/2
            ensure(segment and math.isclose(sum(r["b"] for r in segment), b, abs_tol=1e-9), "等宽条积分不完整")
            layer = ground._layer_at(layers, depth)
            length = math.hypot(b,z1-z0)
            rows.append(dict(x=left, end=right, top=max(0.,(left+right)*height/(2*run)), base=depth,
                             z0=z0, z1=z1, layer=layer.idx, b=b, length=length, cos=b/length, sin=(z1-z0)/length,
                             W=math.fsum(r["W"] for r in segment), surcharge=math.fsum(r["surcharge"] for r in segment),
                             u=math.fsum(r["u"]*r["b"] for r in segment)/b, c=layer.cohesion_kPa,
                             tan_phi=math.tan(math.radians(layer.friction_deg))))
        ensure(index == len(parts), "等宽条积分范围异常")
    fs,resist,drive,iterations = _balance(rows,method)
    return dict(Fs=fs, resisting_kN_m=resist, driving_kN_m=drive, iterations=iterations,
                W_kN_m=sum(r["W"] for r in rows), U_kN_m=sum(r["u"]*r["length"] for r in rows),
                slip_len_m=sum(r["length"] for r in rows), slice_count=len(rows), slices=rows,
                slip_points=points, ground_points=[start,(0.,0.),(run,height)])


def transfer(p):
    reject_unknown(p,{"method","slip_polyline","transfer_terms","required_safety","slope_height_m","slope_ratio_hv"})
    height=ground._get_pos(p,"slope_height_m")
    run=height*ground._get_pos(p,"slope_ratio_hv")
    pts=p.get("slip_polyline")
    terms=p.get("transfer_terms")
    ensure(isinstance(pts,list) and 3<=len(pts)<=80 and isinstance(terms,list) and len(terms)==len(pts)-1,
           "折线每段须对应一组外部条块力，至少两段")
    ensure(all(isinstance(v,list) and len(v)==2 for v in pts),"折点须为 [x,z]")
    points=[tuple(ground._finite(v,"折点") for v in xy) for xy in pts]
    ensure(points[0][0]<0 and points[0][1]==0 and math.isclose(points[-1][0],run)
           and math.isclose(points[-1][1],height),"折线须从坡顶平台入土至坡脚")
    ensure(all(u>x for (x,_),(u,_) in zip(points,points[1:])) and
           all(z>max(0.,height*x/run) for x,z in points[1:-1]),"折点须按坡顶至坡脚顺序且在地表下")
    weight=1.
    rows=[]
    for i in reversed(range(len(terms))):
        term=terms[i]
        ensure(isinstance(term,dict),"条块力须为参数对象")
        keys={"resisting_kN_m","driving_kN_m"}
        if i<len(terms)-1:
            keys.add("psi")
        ensure(set(term)==keys,"除末段外须逐段给出传递系数，末段不得给出")
        if "psi" in term:
            weight*=ground._get_pos(term,"psi")
        resistance=ground._get_nonneg(term,"resisting_kN_m")*weight
        drive=ground._finite(term["driving_kN_m"],"下滑力")*weight
        ensure(weight>0 and all(math.isfinite(v) for v in (weight,resistance,drive)),"传递加权数值越界")
        rows.append(dict(segment=i+1,weight=weight,resistance=resistance,drive=drive))
    rows.reverse()
    r=math.fsum(row["resistance"] for row in rows)
    t=math.fsum(row["drive"] for row in rows)
    ensure(t>0 and math.isfinite(r/t),"加权总下滑力须为正且比值有限")
    required=ground._get_capped_req(p,"required_safety",1.25)
    result=dict(method="transfer",Fs=r/t,Kreq=required,weighted_segments=rows,
                resisting_kN_m=r,driving_kN_m=t,slip_points=points,ground_points=[points[0],(0.,0.),points[-1]],
                pending_items=["条块力、传递系数来源、地下水与几何一致性待核"])
    check=replace(check_ge("给定折线传递系数法",r/t,required,"-"),passed=r/t>=required)
    return CalcResult("safety.pit_ground_slope_foldline","safety","折线传递系数汇总试算",
                      ["随包计算书汇总表达式，适用条文待核"],
                      ["外部条块力按坡顶到坡脚排列，末段权重 1，其余为本段至倒数第二段 ψ 连乘。未反推各段力与 ψ。"],
                      dict(p),result,[check])


def calculate(p, kind):
    if kind=="foldline" and p.get("method")=="transfer":
        return transfer(p)
    method = {"planar":"planar","foldline":"janbu","circular":"bishop"}[kind]
    if kind=="planar" and p.get("method")=="planar_min":
        ensure("surfaces" not in p and "slip_angle_deg" not in p,"解析最小值不接收指定角度")
        method="planar_min"
    if kind == "circular" and p.get("method") == "swedish":
        method = "swedish"
    if kind != "circular" and "surfaces" in p:
        key = "slip_angle_deg" if kind == "planar" else "slip_polyline"
        surfaces = p["surfaces"]
        ensure(key not in p and isinstance(surfaces, list) and 1 <= len(surfaces) <= 32,
               "多滑面须给出 1–32 组参数，且与单滑面互斥")
        common = {k:v for k,v in p.items() if k != "surfaces"}
        trials, best = [], None
        for i, surface in enumerate(surfaces, 1):
            trial = calculate({**common, key:surface}, kind)
            trials.append({"id":i, "Fs":trial.results["Fs"], "slip_points":trial.results["slip_points"]})
            if best is None or trial.results["Fs"] < best.results["Fs"]:
                best = trial
                best.results["control_surface"] = i
        best.params = dict(p)
        best.results["surface_trials"] = trials
        best.assumptions.append("随包手册物理页 405。同一级坡逐个验算给定滑面并取最小值，分级边坡须按级另算。")
        return best
    branches = {"planar":{"slip_angle_deg"}, "foldline":{"slip_polyline"},
                "circular":{"entry_distances_m","center_heights_m","slice_layout","retaining_grade"}}
    reject_unknown(p, {"method","layers","water_depth_m","surcharge_kPa","slope_height_m",
                       "slope_ratio_hv","required_safety","surcharge_position","slice_count"} | branches[kind])
    ensure(p.get("method")==method, "滑面类型与求解方法不匹配")
    height = ground._get_pos(p,"slope_height_m")
    run = height*ground._get_pos(p,"slope_ratio_hv")
    count = req_int(p,"slice_count",8,200) if "slice_count" in p else (20 if method == "swedish" else 40)
    layout = p.get("slice_layout", "uniform" if method == "swedish" else "boundary")
    ensure(layout in ("uniform", "boundary"), "slice_layout 应为 uniform 或 boundary")
    uniform = layout == "uniform"
    layers,total,water,q,_ = ground._profile(p)
    ensure("water_depth_m" in p and water <= total, "须给出勘察范围内的坡顶水位埋深")
    ensure(len(layers)<=50, "最多 50 层")
    position = p.get("surcharge_position","crest")
    ensure(position in ("crest","slope","all"),"超载区域须为 crest、slope 或 all")
    grade = req_int(p, "retaining_grade", 1, 3) if "retaining_grade" in p else None
    floor = {1:1.35, 2:1.30, 3:1.25, None:1.25}[grade]
    required = ground._get_capped_req(p,"required_safety",floor)

    def solve(points):
        return _evaluate("planar" if method=="planar_min" else method,points,layers,water,q,position,height,run,count,uniform)

    if kind=="planar":
        if method=="planar_min":
            ensure(len(layers)==1 and water>=height and (not q or position=="crest"),
                   "解析式限均质无孔压且仅坡顶均布超载")
            lay=layers[0]
            a=2*lay.cohesion_kPa/(lay.gamma_kN_m3*height+2*q)
            ensure(a>0,"无黏聚力时最小值位于退化边界，须另核")
            tangent=math.tan(math.radians(lay.friction_deg))
            cot=run/height
            csc=math.hypot(1,cot)
            angle=math.degrees(math.atan2(1,cot+math.sqrt(a/(tangent+a))*csc))
            minimum=(2*a+tangent)*cot+2*math.sqrt(a*(tangent+a))*csc
        else:
            angle = ground._get_pos(p,"slip_angle_deg")
        ensure(angle < math.degrees(math.atan2(height,run)), "滑面倾角须小于坡面倾角")
        result = solve([(run-height/math.tan(math.radians(angle)),0.),(run,height)])
        result["critical_angle_deg"] = angle
        formula = "指定平面，F = Σ[cL + (W cosα − uL)tanφ] / ΣW sinα。分层按条底取值。"
        if method=="planar_min":
            ensure(math.isclose(minimum,result["Fs"],rel_tol=1e-8),"解析值与楔体平衡复算不一致")
            result.update(analytic_a=a,analytic_minimum=minimum)
            formula="随包平面滑动简式。a=2c/(γH+2q)，cotω=cotα+√(a/(tanφ+a))cscα，Ks,min=(2a+tanφ)cotα+2√(a(tanφ+a))cscα。楔体平衡另算。"
    elif kind=="foldline":
        pts = p.get("slip_polyline")
        ensure(isinstance(pts,list) and 2<=len(pts)<=80, "须给出 2–80 个折点")
        ensure(all(isinstance(v,list) and len(v)==2 for v in pts), "折点须为 [x,z]")
        result = solve([tuple(ground._finite(v,"折点") for v in xy) for xy in pts])
        formula = "简化 Janbu 未修正值 F₀ = Σ(A / cosα) / Σ(W tanα)，未使用经验修正系数。"
    else:
        def vector(key):
            v = p.get(key)
            ensure(isinstance(v,list) and 1<=len(v)<=12, key+" 须为 1–12 项数组")
            return [ground._get_pos({"v":x},"v") for x in v]

        candidates, result = [], None
        for a in vector("entry_distances_m"):
            for h in vector("center_heights_m"):
                cx = (run**2+height**2-a**2+2*height*h)/(2*(run+a))
                radius = math.hypot(cx+a,h)
                ensure(radius-h <= total or cx >= run, "候选滑弧越过勘察底界")
                lo,hi = math.atan2(-a-cx,h),math.atan2(run-cx,height+h)
                points = [(-a,0.)]
                for i in range(1,count):
                    theta = (math.asin((-a+(run+a)*i/count-cx)/radius)
                             if uniform else lo+(hi-lo)*i/count)
                    points.append((cx+radius*math.sin(theta), radius*math.cos(theta)-h))
                points.append((run,height))
                trial = solve(points)
                candidates.append([a,h,trial["Fs"]])
                if result is None or trial["Fs"] < result["Fs"]:
                    result = dict(trial,critical_cx_m=cx,critical_cy_m=-h,critical_R_m=radius)
        result.update(candidates=candidates,arcs_tried_valid=len(candidates))
        formula = "简化 Bishop，F = ΣA / Σ(W sinα)。给定入土距离与圆心高度组合，逐弧过坡脚，仅取候选范围最小值。"
    assumptions = [formula, "坡顶为原点，向坑内为正，深度向下为正。按坡顶、层界、水位与折点切条。底边按弦长，有符号下滑力。"]
    if method == "swedish":
        assumptions[0] = "瑞典条分法，按 EM 1110-2-1902 C-12，F = Σ[cL + (W cosα − uL cos²α)tanφ] / Σ(W sinα)。品茗孔压投影待核。"
    if uniform:
        assumptions[1] = "等宽竖条，层界、水位及坡顶分段积分条重，条底按弦中点取强度。"
    if kind == "circular":
        assumptions.append("随包手册物理页 401–402 与 help.CHM 列出两种方法。仅搜索给定过坡脚候选弧。")
        result["slice_layout"] = layout
        if grade is not None:
            assumptions.append(f"手册第 402 页支挡式结构 {grade} 级限值 {floor:g}，与输入取大值。适用性待核。")
        else:
            assumptions.append("未指定支挡结构等级，1.25 为本地筛查下限。配置 Ks 与分级限值的对应关系待核。")
    if method in ("janbu", "bishop"):
        assumptions.append("A = [cb + (W − ub)tanφ] / (cosα + sinα tanφ / F)。初值 1，最多 200 次，绝对与相对变化均小于 1e-9。")
    assumptions.append("坡顶平台水位水平，水位高于坡脚时按直线降至坡脚，按竖向水头估算孔压。未计坡外积水及外部水压力。")
    result.update(method=method,Kreq=required,pending_items=["同版实测、滑面搜索范围、孔压与专业适用性待核"])
    fs = result["Fs"]
    check = replace(check_ge("指定范围安全系数",fs,required,"-"),passed=fs>=required)
    return CalcResult("safety.pit_ground_slope_"+kind,"safety",
                      {"circular":"圆弧滑面","foldline":"折线滑面","planar":"平面楔体"}[kind]+"分层试算",
                      ["USACE EM 1110-2-1902 附录 C，国内规范适用性待核"],assumptions,dict(p),result,[check])
