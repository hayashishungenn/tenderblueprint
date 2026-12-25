import argparse
import math
import shutil
from pathlib import Path

from accept_cli import check, drawing, read, run


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    root = parser.parse_args().out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    cli = shutil.which("tenderblueprint")
    check(cli, "缺少安装入口")
    print(cli)
    layer = dict(thickness_m=12, gamma_kN_m3=20, gamma_sat_kN_m3=21, cohesion_kPa=8, friction_deg=25)
    data = dict(layers=[layer], water_depth_m=9, slope_height_m=4, slope_ratio_hv=1)
    width = 4*math.sqrt(3)-4
    weight = 40*width
    expected = (8*8+weight*math.cos(math.pi/6)*math.tan(math.radians(25)))/(.5*weight)
    for cid, args in [
        ("PM05-007", dict(method="planar", slip_angle_deg=30)),
        ("PM05-008", dict(method="janbu", slip_polyline=[[-width,0],[4,4]])),
    ]:
        folder, trace, text = run(cli, root, cid, dict(data, **args), cid)
        check(math.isclose(trace["raw"]["Fs"], expected, rel_tol=1e-8), "楔体解析解")
        check(f"{expected:.6g}" in text, "计算书末值")
        path = drawing(folder, 1).query('LINE[layer=="CURVE"]')
        check(math.isclose(path[0].dxf.start.x, -width*1000) and path[-1].dxf.end.y == -4000, "滑面端点")
        check(not trace["raw"].get("blocked_reasons"), "阻断")
    circle = dict(data, method="bishop", entry_distances_m=[1.5], center_heights_m=[2], slice_count=60)
    folder, trace, _ = run(cli, root, "PM05-004", circle, "arc")
    center = (16+16-2.25+16)/11
    radius = math.hypot(center+1.5, 2)
    lines = drawing(folder, 1).query('LINE[layer=="CURVE"]')
    check(len(lines) == 60 and all(math.isclose(math.hypot(e.dxf.end.x/1000-center,
          e.dxf.end.y/1000-2), radius) for e in lines), "圆弧半径")
    raw = trace["raw"]
    drive = resistance = 0.
    for row in raw["slices"]:
        alpha = math.atan2(row["z1"]-row["z0"], row["end"]-row["x"])
        wt = 20*(row["base"]-row["top"])*row["b"]
        drive += wt*math.sin(alpha)
        tangent = math.tan(math.radians(25))
        resistance += (8*row["b"]+wt*tangent)/(math.cos(alpha)+math.sin(alpha)*tangent/raw["Fs"])
    check(abs(drive*raw["Fs"]-resistance) < 1e-5, "圆弧平衡残差")
    _, wet, _ = run(cli, root, "PM05-004", dict(circle, water_depth_m=1), "arc-wet")
    check(wet["raw"]["Fs"] < raw["Fs"], "水位响应")
    beam = dict(nodes=[dict(x=0,y=0,fix=[True,True,False],fx=0,fy=0,mz=0),
                       dict(x=6,y=0,fix=[False,True,False],fx=0,fy=0,mz=0)],
                members=[dict(a=0,b=1,EA_kN=1e6,EI_kNm2=30000,q_kN_m=-8,
                              moment_limit_kNm=35,axial_limit_kN=200)], displacement_limit_mm=6)
    folder, trace, text = run(cli, root, "PM10-005", beam, "beam")
    row = trace["raw"]["member_forces"][0]
    check(math.isclose(row["moment_kNm"],36) and math.isclose(row["displacement_mm"],-4.5), "梁解析解")
    check("超限" in text and "Ry=24kN" in text and drawing(folder,1).query("LINE")[0].dxf.end.x == 6000, "梁书图")
    notes = [e.dxf.text for e in drawing(folder,1).query("TEXT")]
    check(any("-4.5 mm" in note for note in notes), "图纸须区分节点与跨中横移")
    slab = dict(length_m=2,width_m=1,slab_mm=180,slab_limit_kPa=50,punch_limit_kN=30,
                post_count=2,post_limit_kN=20,post_share=.5,
                slab_strip=dict(span_m=3,moment_limit_kNm=10,shear_limit_kN=8,EI_kNm2=4000,deflection_limit_mm=3),
                lower_floors=[dict(storey_m=3.2, slab_capacity_kN=10)])
    samples = Path(__file__).resolve().parents[2]/"examples/safety-parity"
    for cid in ("PM01-004","PM02-025"):
        p = read(samples/cid/"input.json")
        if cid == "PM01-004":
            p.pop("foundation_capacity_kPa")
            p.update(slab_reaction_limit_kN=15)
        folder, trace, _ = run(cli, root, cid, dict(p,support_floor=slab), cid)
        r = trace["raw"]
        expected = 9.3 if cid == "PM01-004" else max(r["post_kN"].values())
        floor = r["support_floor"]
        check(math.isclose(floor["lower_floors"][0]["slab_kN"], expected/2), "逐层回顶")
        check(math.isclose(floor["strip"]["moment_kNm"], expected/4), "楼板弯矩")
        last = drawing(folder, read(folder/"manifest.json")["sheets"])
        check(min(e.dxf.end.y for e in last.query('LINE[layer=="POST"]')) == -3200, "回顶层高")
    nail = dict(depth_m=1, inclination_deg=0, nail_length_m=6, grout_diameter_mm=100,
                bar_diameter_mm=18, bar_strength_MPa=295, bond_strength_kPa=30, nail_axial_design_kN=20)
    data = dict(excavation_depth_m=5, slip_angle_deg=45, stage_depths_m=[2,5],
                rows=[nail,dict(nail, depth_m=3)])
    folder, trace, _ = run(cli, root, "PM05-005", data, "nails")
    for stage, expected in enumerate([5,2], 1):
        force = trace["stages"][stage-1]["nails"][0]["Tu_used_kN"]
        check(math.isclose(force, math.pi*.1*expected*30), "土钉轴向抗拔")
        bond = drawing(folder,stage).query('LINE[layer=="BOND"]')[0]
        check(math.isclose(bond.dxf.start.distance(bond.dxf.end), expected*1000), "锚固段长度")
    tie = dict(projection_m=3, support_arm_m=2, moment_limit_kNm=45, connection_limit_kN=20,
               loads=[dict(x_m=3,force_kN=12)], self_kN_m=0, tie_rise_m=4,
               elastic_tie=dict(EI_kNm2=900, EA_kN=781.25, deflection_limit_mm=50, anchor_limit_kN=12))
    folder, trace, text = run(cli, root, "PM01-028", tie, "elastic")
    check(math.isclose(trace["raw"]["root_kNm"], 18) and "超限" in text, "弹性拉结")
    zone = dict(name="甲区", x_m=0, y_m=0, input=read(samples/"PM02-025/input.json"))
    zone["input"]["bays"] = 2
    folder, trace, _ = run(cli, root, "PM16-003", dict(zones=[zone,dict(zone,name="乙区",x_m=8)]), "zones")
    check(len(drawing(folder,1).query('LINE[layer=="AXIS"]')) == 2 and len(trace["raw"]["zones"]) == 2, "分区")
    print("PASS")


if __name__ == "__main__":
    main()
