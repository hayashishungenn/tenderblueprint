import argparse
import csv
import math
import sqlite3
from pathlib import Path

from inventory import export
from static_compare import ROOT
from tenderblueprint.engineering.materials import get_section

FIELDS=("A_cm2","weight_kg_m","Ix_cm4","Iy_cm4","Wx_cm3","Wy_cm3")
TABLES={
    "HSteel":("tf_type","tf_","tf_H","tf_B","tf_t1","tf_t2"),
    "OtherSteelParaOfHoriGirder":("typecaption","","h","b","d","t"),
    "SlotSteelParaOfHoriGirder":("typecaption","","h","b","d","t"),
}


def fillets(h,b,d,t,r):
    """四个根部圆角按方形减四分之一圆，计算关于板内直角点的零至二次矩。"""
    a=(1-math.pi/4)*r**2
    s=(5/6-math.pi/4)*r**3
    j=(1-5*math.pi/16)*r**4
    u=h/2-t
    area=(2*b*t+2*u*d+4*a)/100
    ix=(b*h**3/12-(b-d)*(2*u)**3/12+4*(u*u*a-2*u*s+j))/10000
    iy=(2*t*b**3/12+2*u*d**3/12+4*(d*d*a/4+d*s+j))/10000
    return dict(zip(FIELDS,(area,area*.785,ix,iy,ix*20/h,iy*20/b)))


def review(db,baseline):
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA trusted_schema=OFF")
    seen=set()
    rows=[]
    for name,_,vendor,spec,field,value,old,*_ in baseline:
        if name not in TABLES or field not in FIELDS or (spec,field) in seen:
            raise ValueError("重复或未知对照行")
        seen.add((spec,field))
        label,prefix,*dims=TABLES[name]
        source,=db.execute(f'SELECT * FROM "{name}" WHERE "{label}"=?',(vendor,))
        material=get_section(spec)
        if [source[k] for k in dims]!=[material[k] for k in ("h_mm","b_mm","tw_mm","tf_mm")]:
            raise ValueError("截面尺寸变化，须重建映射")
        field_id=("A","G","Ix","Iy","Wx","Wy")[FIELDS.index(field)]
        current=material[field]
        supplied=source[prefix+field_id]
        if supplied!=float(value):
            raise ValueError("随包数据与对照批次不一致")
        original=float(old)
        if original==supplied:
            if current!=original:
                raise ValueError("原先相同的字段发生漂移")
            continue
        ref="表 A.1" if material["family"]=="I-beam" else "表 A.2"
        geom=""
        if name=="HSteel":
            radius=source["tf_r"]
            ref=f"根部半径 {radius:g} mm"
            geom=fillets(*(source[k] for k in dims),radius)[field]
            precision=2 if field in FIELDS[:2] else (0 if float(supplied).is_integer() else 1)
            reason=("圆角几何复算符合随包显示精度" if round(geom,precision)==supplied
                    else "几何复算与随包末位差异，取整方式待核")
        elif field=="weight_kg_m":
            reason="标准表理论重量与原面积乘密度近似值的差异"
        elif field=="A_cm2":
            reason="截面面积改按标准表，随包只列一位小数" if spec=="I10" else "截面面积改按标准表"
        elif field=="Wy_cm3" and spec=="[10":
            reason="按弱轴远缘距离 b−z0 复核"
        else:
            reason="按截面特性表复核"+("弱轴" if "y" in field else "强轴")
        if current!=supplied:
            status="保留标准表值，品茗取值待核" if current==original else "已修正，保留与品茗差异"
        else:
            status="修正后同值"
        rows.append((spec,vendor,field,original,supplied,current,round(current-supplied,8),
                     round(geom,6) if geom!="" else "",material["standard"],ref,reason,status))
    if len(seen)!=108 or len(rows)!=77:
        raise ValueError("预期原批次 108 个字段、77 个差异")
    return rows


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--db",type=Path,required=True)
    parser.add_argument("--baseline",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    out=args.out.resolve()
    if not out.is_relative_to((ROOT/"out").resolve()) or out.is_relative_to(args.db.resolve().parent):
        parser.error("仅限独立输出目录")
    db=sqlite3.connect(args.db.resolve().as_uri()+"?mode=ro&immutable=1",uri=True)
    try:
        with args.baseline.open(encoding="utf-8-sig",newline="") as source:
            data=csv.reader(source)
            next(data)
            rows=review(db,data)
    finally:
        db.close()
    out.mkdir(parents=True,exist_ok=False)
    export(out,"steel-77.csv",["本地规格","随包规格","字段","原值","品茗值","复核值","复核减品茗",
                              "独立几何复算","标准","依据","差异说明","状态"],rows)
    print(len(rows),sum(row[3]!=row[5] for row in rows),sum(row[4]==row[5] for row in rows))


if __name__=="__main__":
    main()
