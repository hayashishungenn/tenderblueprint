"""平面刚架一阶弹性分析，单位 kN、m。节点自由度依次为水平、竖向、逆时针转角。"""
import math

from .base import reject_unknown, req_finite, req_int, positive
from .site_models import Sheet, check_le, require


def frame_analysis(cid,p):
    import numpy as np
    from .site_extension import study, TITLES

    reject_unknown(p,{"nodes","members","displacement_limit_mm","section_ratio"})
    nodes, members=p["nodes"],p["members"]
    require(isinstance(nodes,list) and 2<=len(nodes)<=80 and isinstance(members,list) and 1<=len(members)<=160,
            "节点须为 2–80 项，杆件须为 1–160 项")
    ratio=req_finite(p,"section_ratio") if "section_ratio" in p else .5
    require(0<=ratio<=1,"截面相对位置须在 [0,1]")
    dim=3*len(nodes)
    stiffness=np.zeros((dim,dim))
    force=np.zeros(dim)
    fixed=[]
    points=[]
    sheet=Sheet(TITLES[cid]+" · 刚架")
    for i,node in enumerate(nodes):
        reject_unknown(node,{"x","y","fix","fx","fy","mz"})
        points.append((req_finite(node,"x"),req_finite(node,"y")))
        flags=node.get("fix")
        require(isinstance(flags,list) and len(flags)==3 and all(type(b) is bool for b in flags),"节点约束须为三个布尔值")
        fixed.extend(flags)
        force[3*i:3*i+3]=[req_finite(node,key) for key in ("fx","fy","mz")]
    require(len(set(points))==len(nodes),"节点坐标重复")
    data=[]
    for i,m in enumerate(members):
        reject_unknown(m,{"a","b","EA_kN","EI_kNm2","q_kN_m","moment_limit_kNm","axial_limit_kN"})
        a,b=(req_int(m,key,0,len(nodes)-1) for key in ("a","b"))
        x,y=points[a]
        u,v=points[b]
        length=math.hypot(u-x,v-y)
        require(length>1e-6,"零长或过短杆件")
        c,s=(u-x)/length,(v-y)/length
        transform=np.zeros((6,6))
        transform[:3,:3]=transform[3:,3:]=[[c,s,0],[-s,c,0],[0,0,1]]
        k=np.zeros((6,6))
        k[np.ix_([0,3],[0,3])]=positive(m,"EA_kN")/length*np.array([[1,-1],[-1,1]])
        L=length
        k[np.ix_([1,2,4,5],[1,2,4,5])]=positive(m,"EI_kNm2")/L**3*np.array([
            [12,6*L,-12,6*L],[6*L,4*L*L,-6*L,2*L*L],[-12,-6*L,12,-6*L],[6*L,2*L*L,-6*L,4*L*L]])
        q=req_finite(m,"q_kN_m")
        equivalent=q*np.array([0,L/2,L*L/12,0,L/2,-L*L/12])
        indexes=[3*j+r for j in (a,b) for r in range(3)]
        stiffness[np.ix_(indexes,indexes)]+=transform.T@k@transform
        force[indexes]+=transform.T@equivalent
        data.append((indexes,k,transform,equivalent,L,q))
        sheet.line("BEAM",x,y,u,v,f"M{i+1}")
    free=np.flatnonzero(~np.array(fixed))
    d=np.zeros(dim)
    if len(free):
        matrix=stiffness[np.ix_(free,free)]
        require(np.linalg.cond(matrix)<1e12,"刚架存在机构或刚度病态")
        d[free]=np.linalg.solve(matrix,force[free])
    reactions=stiffness@d-force
    require(np.allclose(reactions[free],0,atol=1e-7),"节点平衡残差过大")
    vectors=d.reshape(-1,3)
    maximum=float(max(math.hypot(x,y) for x,y,_ in vectors))
    checks=[check_le("最大节点平移",1000*maximum,positive(p,"displacement_limit_mm"),"mm")]
    rows=[]
    steps=["按局部轴向 EA/L、弯曲 EI/L³ 组装 K，约束消元后 Kff uf = Pf，支反力 R = Ku − P。"]
    for i,(indexes,k,t,load,L,q) in enumerate(data):
        local=t@d[indexes]
        end=k@local-load
        def moment(x):
            return float(-end[2]+end[1]*x+q*x*x/2)
        stations=[0,L]
        if q and 0<-end[1]/q<L:
            stations.append(-end[1]/q)
        peak=max(abs(moment(x)) for x in stations)
        m=members[i]
        x=ratio*L
        deflection=local[1]+local[2]*x+(-end[2]*x*x/2+end[1]*x**3/6+q*x**4/24)/m["EI_kNm2"]
        checks.extend([check_le(f"M{i+1} 指定截面横移",abs(float(deflection))*1000,positive(p,"displacement_limit_mm"),"mm"),
                       check_le(f"M{i+1} 弯矩",peak,positive(m,"moment_limit_kNm"),"kN·m"),
                       check_le(f"M{i+1} 轴力",abs(float(end[0])),positive(m,"axial_limit_kN"),"kN")])
        rows.append(dict(end=end.tolist(),max_moment_kNm=peak,section_m=x,moment_kNm=moment(x),
                         displacement_mm=float(deflection)*1000,shear_kN=float(end[1]+q*x)))
        steps.append(f"M{i+1} 长 {L:.5g} m，|M|max={peak:.6g} kN·m，距起点 {x:.5g} m 处 M={moment(x):.6g} kN·m，局部横移 {deflection*1000:.5g} mm")
    critical = max(range(len(rows)), key=lambda i: abs(rows[i]["displacement_mm"]))
    bending = max(range(len(rows)), key=lambda i: rows[i]["max_moment_kNm"])
    sheet.notes = [f"节点 {len(points)}，杆件 {len(data)}", f"最大节点平移 {maximum*1000:.5g} mm",
                   f"M{bending+1} 弯矩幅值 {rows[bending]['max_moment_kNm']:.5g} kN·m",
                   f"各杆指定截面 x/L = {ratio:.5g}",
                   f"M{critical+1} 局部横移 {rows[critical]['displacement_mm']:.5g} mm",
                   "截面抽查，非全杆位移包络"]
    for i,(rx,ry,mz) in enumerate(reactions.reshape(-1,3)):
        if any(nodes[i]["fix"]):
            steps.append(f"节点 {i+1} 支反力 Rx={rx:.6g} kN，Ry={ry:.6g} kN，Mz={mz:.6g} kN·m")
            if len(sheet.notes) < 11:
                sheet.notes.append(f"节点 {i+1} 反力 ({rx:.4g}, {ry:.4g}) kN")
    result=dict(node_displacements=vectors.tolist(),reactions=reactions.reshape(-1,3).tolist(),member_forces=rows)
    return study(cid,p,[sheet],checks,steps,result,"二维刚接梁柱，均布荷载沿杆件局部 y 正向为正。小变形，不含节点半刚性、屈曲和材料非线性，截面设计另核。")
