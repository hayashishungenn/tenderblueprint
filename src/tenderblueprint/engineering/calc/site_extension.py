"""扩展目录。计算、复用出图和资料登记分别标识。"""
import math

from .base import CalcResult, check_ge as legacy_ge, positive, reject_unknown, req_finite, req_int
from .site_models import Sheet, Study, require, check_le, values

TITLES = {
    "PM03-001": "矩形·板基",
    "PM03-002": "矩形·桩基",
    "PM03-003": "矩形·格构基",
    "PM03-004": "十字·梁基",
    "PM03-005": "十字·桩基",
    "PM03-006": "十字·格构基",
    "PM03-007": "钢平台·格构Ⅰ",
    "PM03-008": "钢平台·格构Ⅱ",
    "PM03-009": "钢平台·格构交叉梁",
    "PM03-010": "预制·小型",
    "PM03-011": "预制·大型",
    "PM03-012": "附着·拉杆",
    "PM03-013": "其他·移动轨道稳定",
    "PM03-014": "其他·坡地桩稳",
    "PM03-015": "其他·单桩",
    "PM03-016": "其他·三桩",
    "PM03-017": "其他·群桩",
    "PM04-001": "临设·用电组织",
    "PM04-002": "临设·供水",
    "PM04-003": "临设·备料",
    "PM04-004": "临设·临时供热",
    "PM07-001": "垂运·升降机",
    "PM07-002": "垂运·格构井架",
    "PM07-003": "垂运·井架棚",
    "PM07-004": "垂运·升降机卸料台",
    "PM07-005": "龙门架·单柱",
    "PM07-006": "龙门架·双柱",
    "PM07-007": "龙门架·三柱",
    "PM08-001": "起重能力与地基·液压汽吊",
    "PM08-002": "起重能力与地基·履带吊",
    "PM08-003": "吊索·梁柱",
    "PM08-004": "吊索·板梯",
    "PM08-005": "吊索·底连墙钢筋笼（原名待核）",
    "PM08-006": "桁架臂汽吊·选机",
    "PM08-007": "桁架臂汽吊·工况校核",
    "PM08-008": "桁架臂汽吊·稳定",
    "PM08-009": "桅杆·倾斜单杆",
    "PM08-010": "桅杆·直立单杆",
    "PM08-011": "桅杆·直立双杆",
    "PM08-012": "异形构件·自重与重心",
    "PM08-013": "吊耳·侧板",
    "PM08-014": "吊耳·顶板",
    "PM08-015": "吊耳·轴式",
    "PM08-016": "配件·绳索",
    "PM08-017": "配件·吊具",
    "PM08-018": "配件·滑车组",
    "PM08-019": "配件·卷扬牵引和锚固配重",
    "PM08-020": "配件·地锚",
    "PM08-021": "其他起重机·轮胎吊稳定",
    "PM09-001": "混凝土·钢筋架",
    "PM09-002": "混凝土·泵送",
    "PM09-003": "混凝土·自约束应力",
    "PM09-004": "混凝土·外约束拉应力",
    "PM09-005": "混凝土·大体积保温",
    "PM09-006": "混凝土·缝距与变形",
    "PM09-007": "混凝土·配料与投料",
    "PM10-001": "钢构·强度及稳定",
    "PM10-002": "钢构·连接",
    "PM10-003": "钢构·格构柱",
    "PM10-004": "钢构·单跨梁",
    "PM10-005": "钢构·简支梁",
    "PM10-006": "钢构·拼接",
    "PM10-007": "钢构·柱脚锚固",
    "PM10-008": "钢构·独基",
    "PM11-001": "专项登记·浅孔预裂",
    "PM11-002": "专项登记·深孔预裂",
    "PM11-003": "专项登记·隧洞光面",
    "PM11-004": "专项登记·爆破安全",
    "PM11-005": "专项登记·控制爆破",
    "PM11-006": "土性·状态折算",
    "PM11-007": "机械·机械需求总量",
    "PM11-008": "机械·推土运输配车",
    "PM11-009": "机械·挖机配车",
    "PM11-010": "机械·碾压与铲运效率",
    "PM11-011": "方量·坡体挖填",
    "PM11-012": "方量·网格挖填",
    "PM12-001": "冬施·拌合加热",
    "PM12-002": "冬施·硬化养护温度",
    "PM12-003": "冬施·运输至成型温度",
    "PM12-004": "冬施·冻深",
    "PM12-005": "冬施·成熟度",
    "PM12-006": "冬施·红外",
    "PM12-007": "冬施·耗热量",
    "PM12-008": "冬施·电热器",
    "PM12-009": "冬施·内通气",
    "PM12-010": "冬施·暖棚",
    "PM12-011": "冬施·蓄热",
    "PM12-012": "冬施·综合蓄热",
    "PM12-013": "冬施·蒸汽毛管模板",
    "PM12-014": "冬施·电极加热",
    "PM13-001": "架体图·扣件落地",
    "PM13-002": "架体图·扣件型钢挑架",
    "PM13-003": "架体图·多排挑梁",
    "PM13-004": "架体图·挑卸料台",
    "PM13-005": "架体图·扣件棚",
    "PM13-006": "架体图·工具棚",
    "PM13-007": "架体图·搁置梁",
    "PM13-008": "架体图·斜道",
    "PM13-009": "架体图·满堂作业",
    "PM13-010": "架体图·满堂支撑",
    "PM13-011": "支模图·扣件梁",
    "PM13-012": "支模图·扣件板",
    "PM13-013": "支模图·圆柱",
    "PM13-014": "支模图·单面墙",
    "PM13-015": "支模图·变间距墙",
    "PM13-016": "支模图·变间距柱",
    "PM13-017": "塔机图·矩形板",
    "PM13-018": "塔机图·矩形桩",
    "PM13-019": "塔机图·矩形格构",
    "PM13-020": "塔机图·十字梁",
    "PM13-021": "塔机图·十字桩",
    "PM13-022": "塔机图·十字格构",
    "PM13-023": "塔机图·平台Ⅰ",
    "PM13-024": "塔机图·平台Ⅱ",
    "PM13-025": "塔机图·附着",
    "PM13-026": "钢构图·钢构详图",
    "PM14-001": "方案·计划",
    "PM14-002": "方案·依据推荐",
    "PM14-003": "方案·收藏",
    "PM14-004": "方案·私有资料预览分享",
    "PM14-005": "方案·素材选取下载",
    "PM15-001": "基础·在线保存与分享",
    "PM15-002": "基础·交互建模",
    "PM15-003": "基础·平面有限元",
    "PM15-004": "架体例·三角附着挑架",
    "PM15-005": "架体例·盘扣棚",
    "PM15-006": "架体例·盘扣三角架",
    "PM15-007": "架体例·钢管斜撑台",
    "PM15-008": "支模例·搁置钢架跨空",
    "PM15-009": "支模例·钢桁架悬挑",
    "PM15-010": "支模例·搁置桁架跨空",
    "PM15-011": "支模例·挑檐线载",
    "PM15-012": "支模例·墙侧承架",
    "PM15-013": "支模例·砼柱临撑",
    "PM15-014": "其他例·后浇带砼柱",
    "PM15-015": "其他例·围挡",
    "PM15-016": "其他例·吊装结构",
    "PM15-017": "成果·任意截面内力位移",
    "PM15-018": "成果·砼框架书",
    "PM15-019": "成果·钢框架书",
    "PM15-020": "成果·材料库与截面扩展",
    "PM16-001": "导入·CAD构件识别",
    "PM16-002": "智绘·高支模分区标图与清单",
    "PM16-003": "智绘·梁板分类及典型截面",
    "PM16-004": "智绘·杆件和拉结自动布置",
    "PM16-005": "智绘·立杆平面",
    "PM16-006": "智绘·纵横水平杆平面",
    "PM16-007": "智绘·支撑立面",
    "PM16-008": "智绘·支撑剖面",
    "PM16-009": "智绘·水平剪刀撑平面",
    "PM16-010": "智绘·竖向剪刀撑投影",
    "PM16-011": "智绘·梁板节点大样",
}


def check_ge(name, actual, limit, unit):
    from dataclasses import replace

    return replace(legacy_ge(name, actual, limit, unit), passed=actual >= limit)


def study(cid,p,sheets,checks,steps,output,scope):
    output.update(pending_items=[scope,"同版本实测和专项专业复核待核"])
    return Study(CalcResult("safety."+cid.lower().replace("-","_"),"safety",TITLES[cid]+"试算",
                 ["依据输入的设计作用与限值，材料、规范条款和组合待核"],[scope],p,output,checks),
                 sheets,steps,{})


def foundation(cid,p,n):
    group = cid.startswith('PM03-') and n in (2,3,5,6,7,8,9,14,15,16,17)
    keys = ("length_m","width_m","vertical_kN","moment_kNm")
    extras = {"pile_points_m","pile_limit_kN","pile_diameter_m"} if group else {"bearing_kPa"}
    reject_unknown(p,set(keys)|extras)
    length,width,force,moment = values(p,*keys)
    s = Sheet(TITLES[cid]+"平面")
    s.box("BASE",length,width,-length/2,-width/2)
    s.line("AXIS",-length/2,0,length/2,0)
    s.line("AXIS",0,-width/2,0,width/2)
    if n in (4,5,6,9):
        s.notes.append("轴线为十字梁中心线，外框为支承范围")
    steps = [f"绕 y 轴 M = {moment:g} kN·m，竖向力 {force:g} kN"]
    if group:
        pts = p["pile_points_m"]
        require(isinstance(pts,list) and 1<=len(pts)<=80,"桩数须为 1–80")
        if n in (15,16):
            require(len(pts)==(1 if n==15 else 3),"桩数与目录号不符")
        dia,limit = values(p,"pile_diameter_m","pile_limit_kN")
        for i,point in enumerate(pts):
            require(isinstance(point,list) and len(point)==2,"桩坐标须为二元组")
            x,y = (req_finite({"x":v},"x") for v in point)
            require(2*abs(x)+dia<=length and 2*abs(y)+dia<=width,"桩越出承台")
            require(all(math.dist(point,other)>=dia for other in pts[:i]),"桩位重叠")
            s.line("POST",x-dia/2,y,x+dia/2,y,f"P{i+1}")
            s.line("POST",x,y-dia/2,x,y+dia/2,f"P{i+1}")
        require(abs(sum(x for x,y in pts))+abs(sum(y for x,y in pts))<1e-8,"原点须在桩群形心")
        if len(pts)==1:
            require(n==15,"只允许单桩目录使用单桩")
            reactions = [force]
        else:
            import numpy as np
            matrix = np.array([[1,x,y] for x,y in pts],float).T
            reactions = np.linalg.lstsq(matrix,[force,moment,0.],rcond=None)[0]
            require(np.allclose(matrix@reactions,[force,moment,0.],atol=1e-7,rtol=1e-9),"桩群无法平衡倾覆矩")
            reactions = reactions.tolist()
        checks = [check_le("最大压桩反力",max(reactions),limit,"kN"),check_ge("最小桩反力",min(reactions),0,"kN")]
        steps += ["刚性承台等刚度，按 ΣR=N、ΣRx=M、ΣRy=0 求最小范数反力" if len(pts)>1 else "单桩承受全部竖向力与弯矩，弯压相互作用待核",
                  *[f"P{i+1} = {v:.6g} kN" for i,v in enumerate(reactions)]]
        output = {"pile_kN":reactions,"head_moment_kNm":moment if len(pts)==1 else 0.}
        s.notes.append(f"{len(pts)} 根，最大反力 {max(reactions):.5g} kN")
    else:
        e = moment/force
        require(e<length/2,"合力位于支承面外")
        q = force/(length*width)
        maximum = q*(1+6*e/length) if e<=length/6 else 2*force/(3*(length/2-e)*width)
        minimum = max(0.,q*(1-6*e/length))
        checks = [check_le("基底峰值压力",maximum,positive(p,"bearing_kPa"),"kPa")]
        steps += [f"e = M/N = {e:.6g} m，按"+("全截面线性" if e<=length/6 else "局部三角形")+"接触",
                  f"pmax = {maximum:.6g} kPa，pmin = {minimum:.6g} kPa"]
        output = {"peak_kPa":maximum,"eccentricity_m":e}
        s.line("LOAD",e,-width/4,e,width/4)
        s.notes.append(f"偏心距 {e:.5g} m")
    return study(cid,p,[s],checks,steps,output,"仅核对单向偏心支承反力。预制拼接、坡地稳定、承台配筋、格构柱及节点另核。")


def lifting(cid,p,n):
    s = Sheet(TITLES[cid]+"受力简图")
    if n==12:
        reject_unknown(p,{"parts","hook_x_m","offset_limit_m"})
        parts = p["parts"]
        require(isinstance(parts,list) and 1<=len(parts)<=100,"须输入分块重量与形心")
        total = sx = sy = 0.
        for i,row in enumerate(parts):
            reject_unknown(row,{"x_m","y_m","weight_kN"})
            x,y,w = req_finite(row,"x_m"),req_finite(row,"y_m"),positive(row,"weight_kN")
            total += w
            sx += w*x
            sy += w*y
            s.line("LOAD",x-.05,y,x+.05,y,f"G{i+1}")
        x,y=sx/total,sy/total
        hook=req_finite(p,"hook_x_m")
        s.line("TIE",hook,y,hook,y+1)
        s.line("AXIS",x,y-.1,x,y+.1)
        checks=[check_le("吊点偏差",abs(hook-x),positive(p,"offset_limit_m"),"m")]
        output={"x_m":x,"y_m":y,"weight_kN":total}
        steps=[f"重心 = Σ(Gi·ri)/ΣGi = ({x:.5g}, {y:.5g}) m"]
    elif n in (1,2,6,7,8,21):
        keys=("load_kN","radius_m","rated_kN","restoring_kNm","foot_kN","area_m2","bearing_kPa")
        reject_unknown(p,set(keys))
        f,r,cap,m,foot,area,soil=values(p,*keys)
        s.line("BEAM",0,0,r,r)
        s.line("LOAD",r,r,r,0)
        checks=[check_le("额定起重量对应力",f,cap,"kN"),check_le("倾覆矩",f*r,m,"kN·m"),
                check_le("最大支承压力",foot/area,soil,"kPa")]
        output={"moment_kNm":f*r,"pressure_kPa":foot/area}
        steps=[f"作业幅度 {r:g} m，M = Fr = {f*r:.6g} kN·m",f"支承压强 R/A = {foot/area:.6g} kPa"]
        s.notes.append("仅幅度有物理意义，臂高示意")
    elif n in (13,14,15,17):
        keys=("force_kN","diameter_mm","width_mm","thickness_mm","bearing_MPa","tension_MPa")
        reject_unknown(p,set(keys))
        f,d,w,t,limit,stress=values(p,*keys)
        require(d<w,"孔径须小于板宽")
        s.box("FRAME",w/1000,w/1000)
        s.line("AXIS",(w-d)/2000,w/2000,(w+d)/2000,w/2000)
        net=f*1000/((w-d)*t)
        bearing=f*1000/(d*t)
        output={"net_MPa":net,"bearing_MPa":bearing}
        checks=[check_le("净截面",net,stress,"MPa"),check_le("孔壁承压",bearing,limit,"MPa")]
        steps=[f"σ = F/((B−d)t) = {net:.6g} MPa，孔壁 F/(dt) = {bearing:.6g} MPa"]
    else:
        keys=("weight_kN","rise_m","spread_m","factor","leg_limit_kN","efficiency")
        reject_unknown(p,set(keys)|{"legs"})
        weight,h,b,factor,limit,eta=values(p,*keys)
        count=req_int(p,"legs",1,40)
        require(eta<=1 and factor>=1,"效率或作用系数越界")
        length=math.hypot(h,b)
        tension=weight*factor*length/(count*h*eta)
        checks=[check_le("单肢轴向需求",tension,limit,"kN")]
        output={"tension_kN":tension,"horizontal_kN":tension*b/length}
        steps=[f"斜长 {length:.5g} m，等分轴力 = GkL/(nηh) = {tension:.6g} kN"]
        s.line("TIE",0,h,b,0)
        s.line("AXIS",0,h,0,0)
        s.notes.append(f"{count} 肢，单肢投影")
    s.notes.extend(steps)
    return study(cid,p,[s],checks,steps,output,"仅核对输入工况的静力需求，设备曲线、索具接头、局部稳定与动力另核。")

def earth(cid,p,n):
    s=Sheet(TITLES[cid])
    if n==6:
        keys=("bank_m3","loose_factor","compact_factor","stock_capacity_m3","pile_width_m","pile_length_m")
        reject_unknown(p,set(keys))
        v,k,j,cap,w,l=values(p,*keys)
        output={"loose_m3":v*k,"compacted_m3":v*j}
        checks=[check_le("松方容量",v*k,cap,"m³")]
        steps=[f"松方 {v:g} × {k:g} = {v*k:.5g} m³，压实后 {v*j:.5g} m³"]
        s.box("SOIL",l,v*k/(l*w))
        s.notes.append("等体积矩形堆料截面")
    elif n<=10:
        keys=("volume_m3","bucket_m3","cycle_min","efficiency","hours","haul_distance_m")
        reject_unknown(p,set(keys)|{"fleet"})
        v,b,t,k,h,d=values(p,*keys)
        count=req_int(p,"fleet",1,10000)
        require(k<=1,"效率不得大于 1")
        unit=60*h*k*b/t
        output={"unit_m3":unit,"machines":math.ceil(v/unit)}
        checks=[check_le("工程量",v,count*unit,"m³")]
        steps=[f"单机产量 60hηV/t = {unit:.6g} m³，至少 {math.ceil(v/unit)} 台"]
        s.line("GROUND",0,0,d,0)
        s.notes.append("运输距离，往返时间计入循环")
    elif n==11:
        keys=("bottom_m","depth_m","ratio","length_m","capacity_m3")
        reject_unknown(p,set(keys))
        b,h,k,l,cap=values(p,*keys)
        v=(b+k*h)*h*l
        output={"volume_m3":v}
        checks=[check_le("挖方量",v,cap,"m³")]
        steps=[f"等截面 V = (B + mH)HL = {v:.6g} m³"]
        s.line("GROUND",-k*h,h,0,0)
        s.line("BASE",0,0,b,0)
        s.line("GROUND",b,0,b+k*h,h)
    else:
        reject_unknown(p,{"grid_m","spacing_m","capacity_m3"})
        grid=p["grid_m"]
        require(isinstance(grid,list) and 2<=len(grid)<=30 and isinstance(grid[0],list) and 2<=len(grid[0])<=30,"方格数据格式错误")
        a,cap=values(p,"spacing_m","capacity_m3")
        cut=fill=0.
        for j,row in enumerate(grid):
            require(isinstance(row,list) and len(row)==len(grid[0]),"网格须为矩形")
            s.line("GROUND",0,j*a,(len(row)-1)*a,j*a)
            for i,z in enumerate(row):
                req_finite({"z":z},"z")
                if j==0:
                    s.line("GROUND",i*a,0,i*a,(len(grid)-1)*a)
                elif i:
                    corners=[z,row[i-1],grid[j-1][i],grid[j-1][i-1]]
                    require(min(corners)>=0 or max(corners)<=0,"同格挖填混合须先按零线划分")
                    v=sum(corners)*a*a/4
                    cut+=max(v,0)
                    fill+=max(-v,0)
        output={"cut_m3":cut,"fill_m3":fill}
        checks=[check_le("挖填总量",cut+fill,cap,"m³")]
        steps=[f"角点高差正挖负填，逐格面积乘四角均值，挖 {cut:.6g} m³，填 {fill:.6g} m³"]
    s.notes.extend(steps)
    return study(cid,p,[s],checks,steps,output,"方量与生产率按输入换算，实际压实系数和施工组织待核。")


def thermal(cid,p,n):
    s=Sheet(TITLES[cid]+" · 热工截面")
    if cid.startswith("PM09") and n in (3,4,6):
        keys=("length_m","height_m","expansion_per_K","drop_K","elastic_MPa","restraint","limit_MPa","gap_mm")
        reject_unknown(p,set(keys))
        l,h,alpha,dt,e,k,cap,gap=values(p,*keys)
        require(k<=1,"约束比例须在 (0,1]")
        stress=e*alpha*dt*k
        movement=l*1000*alpha*dt*(1-k)
        output={"stress_MPa":stress,"movement_mm":movement}
        checks=[check_le("温度应力",stress,cap,"MPa"),check_le("缝宽需求",movement,gap,"mm")]
        steps=[f"σ = EαΔTκ = {stress:.6g} MPa，ΔL = LαΔT(1−κ) = {movement:.6g} mm"]
    elif cid=="PM12-004":
        keys=("conductivity_W_mK","freezing_K_days","latent_MJ_m3","width_m","depth_limit_m")
        reject_unknown(p,set(keys))
        lam,t,latent,l,cap=values(p,*keys)
        h=math.sqrt(2*lam*t*86400/(latent*1e6))
        output={"depth_m":h}
        checks=[check_le("冻结深度",h,cap,"m")]
        steps=[f"一维冻结前沿 z = √(2λI/L) = {h:.6g} m"]
    elif cid=="PM12-005":
        reject_unknown(p,{"length_m","height_m","temperatures_C","interval_h","datum_C","required_K_h"})
        l,h,t,cap=values(p,"length_m","height_m","interval_h","required_K_h")
        temps=p["temperatures_C"]
        require(isinstance(temps,list) and 2<=len(temps)<=200,"温度记录需 2–200 个等长时段")
        base=req_finite(p,"datum_C")
        integral=sum(max(0.,req_finite({"v":v},"v")-base)*t for v in temps)
        output={"maturity_K_h":integral}
        checks=[check_ge("成熟度",integral,cap,"K·h")]
        steps=[f"Σmax(0,T均−T基)Δt = {integral:.6g} K·h"]
    else:
        keys=("length_m","height_m","u_W_m2K","delta_K","efficiency","power_kW","hours")
        details=[]
        if cid=="PM12-013" and "layers" in p:
            reject_unknown(p,(set(keys)-{"u_W_m2K"})|{"layers"})
            layers=p["layers"]
            require(isinstance(layers,list) and layers,"须提供模板各层厚度与导热系数")
            resistance=0.04
            for i,layer in enumerate(layers,1):
                require(isinstance(layer,dict),"各层须为参数对象")
                fields=("thickness_m","conductivity_W_mK")
                reject_unknown(layer,set(fields))
                d,k=values(layer,*fields)
                resistance+=d/k
                details.append(f"第{i}层 d/λ = {d:.6g}/{k:.6g} = {d/k:.6g} m²·K/W")
            u=1/resistance
            details.append(f"K = 1/(0.04 + Σd/λ) = {u:.6g} W/(m²·K)")
            inputs={**p,"u_W_m2K":u}
        else:
            reject_unknown(p,set(keys))
            inputs=p
        l,h,u,dt,eff,cap,t=values(inputs,*keys)
        require(eff<=1,"效率不得大于 1")
        power=u*l*h*dt/(1000*eff)
        output={"power_kW":power,"energy_kWh":power*t}
        checks=[check_le("稳态热损失折算功率",power,cap,"kW")]
        if details:
            output["u_W_m2K"]=u
        steps=details+[f"P = UAΔT/η = {power:.5g} kW，耗能 Pt = {power*t:.6g} kWh"]
    s.box("FRAME",l,h)
    s.notes.extend(steps)
    return study(cid,p,[s],checks,steps,output,"给定边界的单区热工试算。换热系数、设备布置、温度历程和材料性能待核。")


def materials(cid,p):
    keys=("area_m2","thickness_m","usage_kg_m3","loss_factor","available_kg")
    reject_unknown(p,set(keys))
    a,t,q,k,limit=values(p,*keys)
    require(k>=1,"含损耗倍率不得小于 1")
    mass=a*t*q*k
    s=Sheet(TITLES[cid]+" · 等面积平面")
    s.box("SLAB",math.sqrt(a),math.sqrt(a))
    s.notes=[f"面积 {a:g} m²，厚 {t:g} m",f"备料 {mass:.6g} kg"]
    return study(cid,p,[s],[check_le("备料",mass,limit,"kg")],[f"材料需求 = 面积 × 厚度 × 单耗 × 损耗倍率 = {mass:.6g} kg"],
                 {"mass_kg":mass},"单种材料按输入单耗折算，配合比和检验另核。")


REGISTERED = {
    "PM03-012":"safety.tower_crane_attachment","PM04-001":"electrical.temp_power",
    "PM04-002":"safety.temp_water_supply","PM07-001":"safety.hoist_foundation",
    "PM09-002":"safety.concrete_pumping","PM09-005":"safety.mass_concrete_thermal",
    "PM10-001":"structural.steel_member","PM10-002":"structural.high_strength_bolt",
    "PM10-006":"structural.high_strength_bolt","PM10-007":"structural.steel_column_base",
    "PM12-001":"safety.winter_concrete_thermal","PM12-002":"safety.winter_concrete_thermal",
    "PM12-003":"safety.winter_concrete_thermal",
}


def registered(cid,p):
    from .registry import run_calculation
    args=dict(p)
    s=Sheet(TITLES[cid]+" · 布置与参数")
    if cid=="PM03-012":
        h,step=values(p,"tower_height_m","attachment_spacing_m")
        require(1<=h/step<=120,"附着层数越界")
        s.line("POST",0,0,0,h)
        for i in range(1,int(h/step)+1):
            s.line("TIE",0,i*step,step,i*step)
        s.notes.append("仅竖向间距按输入，水平长度示意")
    elif cid=="PM04-001":
        s.line("POWER",0,0,positive(args,"route_m"),0)
        args.pop("route_m")
        s.notes.append("配电路径长度，电压降待核")
    elif cid=="PM04-002":
        s.line("WATER",0,0,positive(p,"pipe_length_m"),0)
    elif cid=="PM07-001":
        s.box("BASE",*values(p,"foundation_length_m","foundation_width_m"))
    elif cid=="PM09-002":
        s.line("PIPE",0,0,positive(p,"horizontal_length_m"),0)
    elif cid=="PM10-001":
        s.line("BEAM",0,0,positive(p,"span_m"),0)
    elif cid in ("PM10-002","PM10-006"):
        d=positive(p,"bolt_diameter_mm")/1000
        s.box("BOLT",d,d)
        s.notes.append("螺栓直径外包框，孔距及边距待核")
    elif cid=="PM10-007":
        s.box("BASE",p["base_plate_length_mm"]/1000,p["base_plate_width_mm"]/1000)
    else:
        s.box("SLAB",positive(p,"length_m"),positive(p,"thickness_m"))
        args.pop("length_m")
        if cid.startswith("PM12"):
            args.pop("thickness_m")
    transport={"mixer":.25,"open_large":.20,"open_small":.30,"closed":.10,"cart":.50}
    if cid=="PM12-003" and "transport" in args:
        mode=args.pop("transport")
        require(isinstance(mode,str) and mode in transport,"未知运输方式")
    result=run_calculation(REGISTERED[cid],args)
    result.params=dict(p)
    steps=[f"{c.name} 计算 {c.actual:.6g}，限值 {c.limit:.6g} {c.unit}" for c in result.checks]
    if cid=="PM12-001":
        cw,ci=(4.2,0) if p["aggregate_temp_C"]>0 else (2.1,335)
        result.results.update(cw=cw,ci=ci)
        steps.insert(0,f"手册第 505 页，骨料温度 {p['aggregate_temp_C']} ℃，cw={cw}，ci={ci}。缺骨料含水量，仅列系数，温度仍按本地近似式。")
    if cid=="PM12-003" and "transport" in p:
        result.results["transport_alpha"]=transport[mode]
        steps.insert(0,f"手册第 506 页，{mode} 运输损失系数 α={transport[mode]:g}。缺运输时间与转运次数，入模温度仍按本地近似式。")
    s.notes.extend(steps[:5])
    return Study(result,[s],steps,{})

DRAW = dict(zip((f"PM13-{i:03}" for i in range(1,27)), [
    "PM01-004","PM01-023","PM01-021","PM01-042","PM01-053","PM01-053","PM01-027","PM01-054",
    "PM01-045","PM01-046","PM02-019","PM02-036","PM02-048","PM02-051","PM02-052","PM02-047",
    "PM03-001","PM03-002","PM03-003","PM03-004","PM03-005","PM03-006","PM03-007","PM03-008",
    "PM03-012","PM10-007"],strict=True))
RECORDS = {cid for cid in TITLES if cid.startswith("PM14") or cid in ("PM15-001","PM15-020")
           or (cid.startswith("PM11") and int(cid[-3:])<=5)}


def record(cid,p):
    from .base import req_str
    reject_unknown(p,{"items","selected"})
    rows=p.get("items")
    require(isinstance(rows,list) and 1<=len(rows)<=100,"资料清单须为 1–100 条")
    fields = {"PM14-001":"days","PM14-002":"discipline","PM14-003":"tag","PM14-004":"digest",
              "PM14-005":"digest","PM15-001":"digest","PM15-020":"area_mm2"}
    key=fields.get(cid,"reviewer_role")
    index={}
    for item in rows:
        reject_unknown(item,{"id",key})
        name=req_str(item,"id")
        require(name not in index,"资料编号重复")
        if key=="days":
            value=req_int(item,key,1,36500)
        elif key=="area_mm2":
            value=positive(item,key)
        else:
            value=req_str(item,key)
            if key=="digest":
                import re
                require(re.fullmatch("[a-f0-9]{64}",value),"须登记 SHA-256")
        index[name]=value
    selected=p["selected"]
    require(isinstance(selected,list) and selected and all(isinstance(i,str) and i in index for i in selected)
            and len(set(selected))==len(selected),"选项重复或未登记")
    result=dict(title=TITLES[cid],scope="local_record",selected={i:index[i] for i in selected},
                remote_action=False,reference_status="pending",construction_use_allowed=False)
    if key=="days":
        result["sequential_days"]=sum(index[i] for i in selected)
    return result


def zone_layout(cid, p, n):
    from dataclasses import replace
    from .base import req_str

    reject_unknown(p, {"zones"})
    zones = p["zones"]
    require(isinstance(zones, list) and 1 <= len(zones) <= 20, "须提供 1–20 个矩形分区")
    plan = Sheet("支撑区域索引")
    bounds, results, sheets, steps, checks = [], {}, [], [], []
    total_area = total_posts = 0
    for i, zone in enumerate(zones, 1):
        reject_unknown(zone, {"name", "x_m", "y_m", "input"})
        name = req_str(zone, "name")
        require(name not in results and len(name) <= 24, "分区名重复或过长")
        x, y = req_finite(zone, "x_m"), req_finite(zone, "y_m")
        args = zone["input"]
        require(isinstance(args, dict) and "zones" not in args, "各分区须独立指定条带参数")
        model = layout(cid, args, n)
        length, width = args["span_m"]*args["bays"], args["width_m"]
        for a,b,u,v in bounds:
            require(x >= u or y >= v or x+length <= a or y+width <= b, "分区内部重叠")
        bounds.append((x,y,x+length,y+width))
        plan.box("FRAME", length, width, x, y)
        code = f"Z{i}"
        plan.line("AXIS", x, y, x+length, y+width, code)
        area = length*width
        total_area += area
        total_posts += model.quantities["posts"]
        steps.append(f"{code} {name}，原点 ({x:g},{y:g}) m，面积 {area:.6g} m²，立杆 {model.quantities['posts']} 根")
        steps.extend(model.steps)
        checks.extend(replace(c, name=code+" "+c.name) for c in model.result.checks)
        results[name] = dict(code=code, quantities=model.quantities, values=model.result.results,
                             assumptions=model.result.assumptions)
        for sheet in model.sheets:
            sheet.title = code+" "+sheet.title
            sheets.append(sheet)
    plan.notes = [f"分区 {len(zones)}，总面积 {total_area:.6g} m²", f"独立立杆共 {total_posts} 根",
                  "详图以各分区原点计量，交界处另核"]
    model = study(cid,p,[plan,*sheets],checks,steps,{"zones":results},
                  "各区独立试排。分区边界共杆、荷载传递、斜撑受力及节点构造待核。")
    model.quantities.update(zone_area_m2=total_area, posts=total_posts)
    return model


def layout(cid,p,n):
    if n != 1 and "zones" in p:
        return zone_layout(cid,p,n)
    if n==1:
        import io
        import ezdxf
        from .base import req_str
        reject_unknown(p,{"dxf_text","layer","expected_count"})
        text=req_str(p,"dxf_text")
        require(len(text)<2_000_000,"仅受理小型文本 DXF")
        doc=ezdxf.read(io.StringIO(text+"\n"))
        require(doc.units==4,"DXF 须显式采用毫米")
        sheet=Sheet("DXF 直线构件识别")
        layer=req_str(p,"layer")
        for entity in doc.modelspace().query("LINE"):
            if entity.dxf.layer==layer:
                a,b=entity.dxf.start,entity.dxf.end
                require(a.z==b.z==0,"仅接受 XY 平面直线")
                sheet.line("BEAM",a.x/1000,a.y/1000,b.x/1000,b.y/1000,entity.dxf.handle)
        require(1<=len(sheet.lines)<=1000,"目标图层缺少直线或超过 1000 条")
        lengths=[math.hypot(x-u,y-v) for _,x,y,u,v,_ in sheet.lines]
        expected=req_int(p,"expected_count",1,1000)
        sheet.notes=[f"{len(lengths)} 根，总长 {sum(lengths):.5g} m"]
        return study(cid,p,[sheet],[check_le("识别根数上限",len(lengths),expected,"根"),
                     check_ge("识别根数下限",len(lengths),expected,"根")],sheet.notes,
                     {"lengths_m":lengths},"仅识别指定图层上的独立 LINE，未处理块参照及三维投影。")
    from .site_models import shoring
    beam = n in (3,8,11)
    model=shoring("PM02-025" if beam else "PM02-039",p)
    plan,elev,cut=model.sheets
    length=p["span_m"]*p["bays"]
    width,height=p["width_m"],p["support_height_m"]
    if n in (4,6,9,10):
        for i in range(p["bays"]+1):
            x=i*p["span_m"]
            plan.line("FRAME",x,0,x,width,f"H{i+1}")
    if n in (9,10):
        target=plan if n==9 else elev
        rise=width if n==9 else height
        target.line("BRACE",0,0,length,rise,"B1")
        target.line("BRACE",0,rise,length,0,"B2")
        model.quantities["diagonal_m"]=2*math.hypot(length,rise)
        target.notes.append("整区交叉投影，分段及节点另核")
    if n==2:
        model.quantities["zone_area_m2"]=length*width
        plan.notes.append(f"单区面积 {length*width:.6g} m²")
    model.sheets={2:[plan],3:[cut],4:[plan,elev],5:[plan],6:[plan],7:[elev],8:[cut],
                  9:[plan],10:[elev],11:[cut,plan]}[n]
    model.result.title=TITLES[cid]+" · 单区试排"
    model.result.assumptions.append("依据输入单区支撑条带生成。多区拼接、斜撑受力、节点连接细节及自动分类待核。")
    return model


def extend(cid,p,solve):
    from .site_frame import frame_analysis
    m,n=int(cid[2:4]),int(cid[-3:])
    if cid in DRAW or cid in ("PM07-003","PM07-004"):
        source=DRAW.get(cid) or ("PM01-053" if n==3 else "PM01-042")
        model,history=solve(source,p)
        model.result.title=TITLES[cid]+" · "+model.result.title
        model.result.results["source_catalog"]=source
        model.result.assumptions.append("复用 "+source+" 的计算图，独立编辑及专用构造待核。")
        return model,history
    if cid in REGISTERED:
        return registered(cid,p),[]
    if m==3 or cid=="PM10-008":
        return foundation(cid,p,n),[]
    if m==8:
        return lifting(cid,p,n),[]
    if m==11:
        return earth(cid,p,n),[]
    if cid in ("PM04-003","PM09-007"):
        return materials(cid,p),[]
    if m in (4,12) or (m==9 and n!=1):
        return thermal(cid,p,n),[]
    if m==16:
        return layout(cid,p,n),[]
    if m in (7,9,10,15):
        return frame_analysis(cid,p),[]
    raise ValueError("该项仅支持资料登记")
