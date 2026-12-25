"""仓外调用已安装 CLI。独立按输入手算，不导入项目求解器。"""
import argparse
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

import ezdxf
from pypdf import PdfReader


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def read(path):
    return json.loads(path.read_bytes())


def run(cli, root, cid, data, tag, valid=True):
    source = root / (tag+".json")
    source.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
    out = root/cid
    with tempfile.TemporaryDirectory() as cwd:
        response = subprocess.run([cli, "calc", "--catalog-id", cid, "--input", str(source),
                                   "--out-bundle", str(out), "--json"], cwd=cwd, capture_output=True, timeout=120)
    pointer = read(out/"current.json")
    if not valid:
        check(response.returncode and pointer["state"] == "failed", "无效输入仍可发布")
        return
    check(response.returncode == 0 and pointer["state"] == "ready", tag+" 生成失败")
    folder = out/pointer["run_id"]
    manifest = read(folder/"manifest.json")
    check(manifest["reference_status"] == "pending" and not manifest["construction_use_allowed"], tag)
    pages = PdfReader(folder/"report.pdf").pages
    text = "".join("".join(page.extract_text().split()) for page in pages)
    check(cid in text and "禁止用于施工" in text and "品茗实测待核" in text, "缺试算警告")
    atlas = PdfReader(folder/"drawings.pdf").pages
    check(len(atlas) == manifest["sheets"], "图册页数")
    for page in atlas:
        check(abs(float(page.mediabox.width)*25.4/72-420) < .1 and
              abs(float(page.mediabox.height)*25.4/72-297) < .1, "A3 图幅")
    print(tag, folder.name, len(pages), len(atlas), manifest["warning"], flush=True)
    return folder, read(folder/"trace.json"), text


def drawing(folder, number):
    doc = ezdxf.readfile(folder/f"{folder.parent.name}-D{number:02}.dxf")
    check(doc.units == 4 and not doc.audit().errors, "DXF 单位或结构")
    return doc.modelspace()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    cli = shutil.which("tenderblueprint")
    check(cli, "缺少已安装程序")
    print(cli)
    samples = Path(__file__).resolve().parents[2]/"examples/safety-parity"
    a, b, c = "PM01-004", "PM02-025", "PM05-001"
    frame, beam, pit = [read(samples/cid/"input.json") for cid in (a,b,c)]
    f0, t0, _ = run(cli, root, a, frame, "ground")
    frame.pop("foundation_capacity_kPa")
    frame.update(tie_horizontal_spacing_m=1.5, slab_reaction_limit_kN=8)
    f1, t1, text = run(cli, root, a, frame, "slab")
    check(math.isclose(t1["raw"]["slab_reaction_kN"], 9.3) and "超限" in text, "楼板反力")
    check(math.isclose(t1["raw"]["Nl_std_kN"], 5.457) and t0["raw"]["N_wind_kN"] == t1["raw"]["N_wind_kN"], "拉结变参")
    for f, n in [(f0,9),(f1,18)]:
        check(len(drawing(f,2).query('LINE[layer=="TIE"]')) == n, "连墙件数量")
    beam.update(continuous=True, longitudinal_limit_kNm=15, bays=3, extra_posts_m=[.3,.6,.9])
    f2, t2, text = run(cli, root, b, beam, "shared")
    check("300mm" in text and math.isclose(sum(t2["raw"]["post_kN"].values()), 40.23), "共柱总反力")
    check([round(e.dxf.start.x) for e in drawing(f2,3).query('LINE[layer=="POST"]')] ==
          [0,300,600,900,1200], "横剖支点")
    beam["extra_posts_m"] = [.4,.85]
    f3, t3, _ = run(cli, root, "PM02-026", beam, "split")
    check(math.isclose(t3["raw"]["post_kN"]["P2-2"], 1.32*3.975*.25/.45), "偏心分柱")
    check(len(drawing(f3,3).query('LINE[layer=="POST"]')) == 4, "分柱图")
    pit.update(layers=[dict(thickness_m=15, unit_weight_kN_m3=18, saturated_unit_weight_kN_m3=20,
                            friction_deg=0, cohesion_kPa=0)], surcharge_kPa=0, embedment_m=7,
               stages=[dict(depth_m=4, water_depth_m=8)])
    f4, t4, text = run(cli, root, c, pit, "dry")
    check(math.isclose(t4["stages"][0]["moment_kNm"], 768) and "11m" in text, "三角形侧压弯矩")
    pit["stages"][0]["water_depth_m"] = 2
    f5, t5, _ = run(cli, root, c, pit, "wet")
    check(math.isclose(t5["stages"][0]["force_kN"], 148), "水位变更")
    for f, z in [(f4,-8000),(f5,-2000)]:
        face = drawing(f,2)
        check(min(e.dxf.end.y for e in face.query('LINE[layer=="WALL"]')) == -11000, "桩底")
        check(face.query('LINE[layer=="WATER"]')[0].dxf.start.y == z, "水位标高")
    run(cli, root, c, dict(pit, embedment_m=1), "invalid", False)
    check((f5/"report.pdf").exists(), "历史包丢失")
    run(cli, root, c, pit, "recovery")
    print("PASS")


if __name__ == "__main__":
    main()
