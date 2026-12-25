import json
import math
from pathlib import Path

import pytest

from tenderblueprint.engineering.calc.site_bundle import solve

SAMPLES = Path(__file__).resolve().parents[2] / "examples/safety-parity/synthetic.json"
CASES = {cid:g["input"] for g in json.loads(SAMPLES.read_text("utf8")) for cid in g["ids"]}


@pytest.mark.parametrize("height,grade,factor", [(40,2,1.),(40.001,1,1.1)])
def test_scaffold_grade(height, grade, factor):
    cid = "PM01-004"
    s = solve(cid, dict(CASES[cid], height_m=height))[0]
    assert s.result.results["auto_safety_grade"] == grade
    assert s.result.results["auto_importance_factor"] == factor
    assert any(f"自动等级 {grade}" in note for note in s.sheets[1].notes)


@pytest.mark.parametrize("cid", ["PM02-025","PM02-026","PM02-039"])
def test_head_and_top_step(cid):
    for length, ok in [(.65,True),(.65001,False)]:
        p = dict(CASES[cid], jack_overhang_m=length, top_step_m=1)
        s = solve(cid,p)[0]
        assert next(c for c in s.result.checks if "悬臂长度" in c.name).passed is ok
        z = [line[2] for line in s.sheets[1].lines if line[0]=="FRAME"]
        assert z[-1] == pytest.approx(p["support_height_m"]-length)
        assert z[-1]-z[-2] == pytest.approx(1)
    with pytest.raises(ValueError):
        solve(cid, dict(p,top_step_m=5))


def test_split_posts_and_material_limits():
    cid = "PM02-026"
    p = dict(CASES[cid], continuous=True, extra_posts_m=[.4,.85], longitudinal_limit_kNm=15)
    r = solve(cid,p)[0]
    assert sum(v for k,v in r.result.results["post_kN"].items() if k.endswith(("-2","-3"))) == pytest.approx(
        p["span_m"]*p["bays"]*p["beam_width_m"]*(p["beam_height_m"]-p["slab_m"])*p["density_kN_m3"])
    for grade, ok in [("Q235",False),("Q345",True)]:
        s = solve("PM02-038",dict(CASES["PM02-038"],post_grade=grade,step_m=2))[0]
        assert next(c for c in s.result.checks if c.name=="手册碗扣步距").passed is ok


@pytest.mark.parametrize("grade,floor",[(1,1.35),(2,1.3),(3,1.25)])
def test_ordinary_slices(grade,floor):
    cid = "PM05-004"
    p = dict(CASES[cid],method="swedish",retaining_grade=grade,water_depth_m=2,required_safety=1.2)
    r = solve(cid,p)[0].result.results
    assert r["Kreq"] == floor and r["slice_count"] == 20
    assert max(row["b"] for row in r["slices"])-min(row["b"] for row in r["slices"]) < 1e-9
    terms = []
    for row in r["slices"]:
        a = math.atan2(row["z1"]-row["z0"],row["b"])
        terms.append((row["c"]*row["length"]+(row["W"]-row["u"]*row["b"])*math.cos(a)*row["tan_phi"],
                      row["W"]*math.sin(a)))
    assert r["Fs"] == pytest.approx(sum(v for v,_ in terms)/sum(d for _,d in terms))
    assert r["iterations"] == 0 and r["U_kN_m"] > 0
    assert solve(cid,dict(p,required_safety=1.6))[0].result.results["Kreq"] == 1.6


@pytest.mark.parametrize("cid,key,values", [
    ("PM05-007","slip_angle_deg",[30,20,25]),
    ("PM05-008","slip_polyline",[[[-3,0],[0,3],[6,5]],[[-2,0],[0,2],[6,5]]]),
])
def test_multiple_surfaces(cid,key,values):
    p = dict(CASES[cid])
    p.pop(key)
    expected = [solve(cid,{**p,key:v})[0].result.results["Fs"] for v in values]
    s = solve(cid,dict(p,surfaces=values))[0]
    assert s.result.results["Fs"] == min(expected)
    assert s.result.results["control_surface"] == expected.index(min(expected))+1
    assert any(a[0]=="ALTERNATE" for a in s.sheets[0].lines)
    with pytest.raises(ValueError):
        solve(cid,dict(CASES[cid],surfaces=values))
    with pytest.raises(ValueError):
        solve(cid,dict(p,surfaces=[*values,None]))


def test_manual_three_spans_edge_moment():
    from tenderblueprint.engineering.calc.site_continuous import continuous

    loads, _, _ = continuous([0,6,12,18],11.76)
    assert round(loads[0]**2/(2*11.76),2) == 33.87


def test_manual_thermal_layers():
    p=dict(length_m=4,height_m=2,delta_K=15,efficiency=.8,power_kW=2,hours=3,
           layers=[dict(thickness_m=.02,conductivity_W_mK=.5),
                   dict(thickness_m=.06,conductivity_W_mK=.5)])
    study=solve("PM12-013",p)[0]
    assert study.result.results["u_W_m2K"] == pytest.approx(5)
    assert study.result.results["power_kW"] == pytest.approx(.75)
    assert any("0.04" in line for line in study.sheets[0].notes)
    for bad in [dict(p,layers=[]),dict(p,u_W_m2K=3),dict(p,layers=[{}])]:
        with pytest.raises(ValueError):
            solve("PM12-013",bad)
    with pytest.raises(ValueError):
        solve("PM12-014",p)


@pytest.mark.parametrize("cid",["PM02-030","PM02-041"])
def test_frame_layout(cid):
    p=dict(CASES[cid],frame_width_m=1.2,frame_clear_m=.6,frame_span_m=1.5)
    assert solve(cid,p)[0].result.results["frame_pitch_m"] == pytest.approx(1.8)
    bad=solve(cid,dict(p,frame_clear_m=.61,frame_span_m=1.51))[0]
    assert sum(not c.passed for c in bad.result.checks if "手册建议门架" in c.name)==2
    with pytest.raises(ValueError):
        solve(cid,dict(CASES[cid],frame_width_m=1))


def test_transport_and_aggregate_lookup():
    cases=json.loads(SAMPLES.with_name("extended.json").read_text("utf8"))
    p=next(g["input"] for g in cases if "PM12-001" in g["ids"])
    for temp,cw,ci in [(0,2.1,335),(-5,2.1,335),(.01,4.2,0)]:
        r=solve("PM12-001",dict(p,aggregate_temp_C=temp))[0].result.results
        assert (r["cw"],r["ci"])==(cw,ci)
    for mode,alpha in zip(("mixer","open_large","open_small","closed","cart"),(.25,.2,.3,.1,.5)):
        r=solve("PM12-003",dict(p,transport=mode))[0].result.results
        assert r["transport_alpha"]==alpha
    with pytest.raises(ValueError):
        solve("PM12-003",dict(p,transport="unknown"))


def test_static_comparison_preserves_uncertainty(tmp_path,monkeypatch):
    import csv
    from types import SimpleNamespace

    monkeypatch.syspath_prepend(str(SAMPLES.parents[2]/"scripts/safety_parity"))
    import static_compare as audit

    cell="字段=10"
    body="尺寸允许偏差\x01".encode("utf-16-le")
    header=b"\xec\xa5"+bytes(22)+(32).to_bytes(4,"little")+(32+len(body)).to_bytes(4,"little")
    assert audit.doc_fragment(header+body).strip()=="尺寸允许偏差 [图表待核]"
    assert audit.doc_fragment(header+body[:-1])==""
    payload=b"1 1 0 8 0 0\r\n"+(cell+"\u2029").encode("utf-16-le")
    assert [r[2] for r in audit.rvf(payload)]==[cell]
    assert "GF" not in audit.BIND["TEarthSlopeStability"]
    monkeypatch.setattr(audit,"documents",lambda app: iter([
        ("sample.pdf","21","K=1/R"),("sample.pdf","22","建议取值 20 mm"),
        ("sample.pdf","23","条分法"),("sample.pdf","24","")]))
    assert audit.extract_documents(tmp_path,tmp_path)["空文本"]==1
    targets=[dict(catalog_id=str(i),task="样例",manual_page=page)
             for i,page in enumerate(["21","23","-"])]
    cases={str(i):({},SimpleNamespace(steps=["试算"]),[]) for i in range(3)}
    assert audit.review(tmp_path,targets,cases)==2
    with (tmp_path/"review.csv").open(encoding="utf-8-sig") as f:
        rows=list(csv.reader(f))[1:]
    assert "K=1/R" in rows[0][3] and "条分法" not in rows[0][3]
    assert "条分法" in rows[1][3] and rows[2][3]=="无可定位文本"
    assert all(r[-1]=="待核" for r in rows)
