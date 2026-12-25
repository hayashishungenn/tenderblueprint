import io
import json
import math
from pathlib import Path

import pytest
from PIL import Image

from tenderblueprint.engineering.calc.site_bundle import solve
from tenderblueprint.engineering.materials import get_section

ROOT=Path(__file__).resolve().parents[2]
CASES={cid:g["input"] for g in json.loads((ROOT/"examples/safety-parity/synthetic.json").read_bytes())
       for cid in g["ids"]}


@pytest.mark.parametrize("cid,key,category,k",[
    ("PM01-004","foundation_capacity_kPa","granular",.4),
    ("PM01-004","foundation_capacity_kPa","clay",.5),
    ("PM02-039","soil_capacity_kPa","natural_granular",.8),
    ("PM02-039","soil_capacity_kPa","natural_fine",.9),
    ("PM02-026","soil_capacity_kPa","fill_fine",.5),
    ("PM02-026","soil_capacity_kPa","fill_granular",.4),
    ("PM02-025","soil_capacity_kPa","rock_concrete",1.),
])
def test_bearing(cid,key,category,k):
    p=dict(CASES[cid],bearing_reference=dict(category=category,fak_kPa=200))
    with pytest.raises(ValueError):
        solve(cid,p)
    p.pop(key)
    s=solve(cid,p)[0]
    assert s.result.params==p and s.result.results["adjusted_capacity_kPa"]==200*k
    assert any(c.limit==200*k and c.unit=="kPa" for c in s.result.checks)
    assert any("地基系数" in line for sheet in s.sheets for line in sheet.notes)
    with pytest.raises(ValueError):
        solve(cid,dict(p,bearing_reference=dict(category="unknown",fak_kPa=200)))


@pytest.mark.parametrize("table",["DB32/T5173-2025","DB42/T2133-2023"])
def test_cantilever(table):
    cid="PM01-023"
    p=dict(CASES[cid],deflection_table=table)
    s=solve(cid,p)[0]
    limits=[c.limit for c in s.result.checks if "挠度" in c.name]
    assert limits==pytest.approx([p["cantilever_length_m"]*4,p["cantilever_length_m"]*5])
    assert any(table in line for line in s.sheets[0].notes)
    with pytest.raises(ValueError):
        solve(cid,dict(p,deflection_table="unknown"))


@pytest.mark.parametrize("cid",["PM05-001","PM05-006"])
def test_given_dry_slices(cid):
    row=dict(width_m=1,weight_kN_m=18,surcharge_kPa=2,alpha_deg=30,friction_deg=30,cohesion_kPa=3)
    data=dict(dry=True,slices=[row,dict(row,alpha_deg=0)],required_K=1.5)
    p=dict(CASES[cid],dry_slip=data)
    s=solve(cid,p)[0]
    expected=(3*2/math.sqrt(3)+10+3+20/math.sqrt(3))/10
    assert s.result.results["dry_Ks"]==pytest.approx(expected)
    assert s.result.results["dry_driving_kN_m"]==pytest.approx(10)
    assert len(s.sheets[-1].lines)==2
    assert any("Ks =" in line for line in s.steps)
    for bad in [dict(dry=False),dict(slices=[row]),dict(slices=[dict(row,alpha_deg=-30)]*2),
                dict(slices=[dict(row,pore_pressure=10),row])]:
        with pytest.raises(ValueError):
            solve(cid,dict(p,dry_slip={**data,**bad}))


@pytest.mark.parametrize("grade,gamma",[(1,1.10),(2,1.),(3,.90)])
def test_pit_sidewall(grade,gamma):
    cid="PM05-001"
    p=dict(CASES[cid],embedment_m=3,sidewall_grade=grade)
    s,history=solve(cid,p)
    assert s.result.results["sidewall_importance"]==gamma
    assert history==solve(cid,dict(CASES[cid],embedment_m=3))[1]
    assert "Ka=" in s.steps[-1]
    with pytest.raises(ValueError):
        solve(cid,dict(p,sidewall_grade=0))


def test_binary_resources(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"scripts/safety_parity"))
    import deep_resources as dr
    text="试算 K=1.2"
    blob=b"\xb0\x04\x02\0"+b"\xff"*4+len(text).to_bytes(4,"little")+text.encode("utf-16-le")+bytes(2)
    assert list(dr.literals(blob))==[(0,"算式片段",text)]
    assert not list(dr.literals(blob[:-1]))
    buf=io.BytesIO()
    Image.new("RGB",(4,3)).save(buf,"PNG")
    data=buf.getvalue()
    assert list(dr.images(b"x"+data))==[(1,4,3,data,"png")]
    assert not list(dr.images(data[:-1]))


@pytest.mark.parametrize("spec",["I10","I12.6","I14","I16","I18","I20a","I20b","I25a","I28a","I36a","[10","HW150x150","HW200x200","HW250x250","HW300x300","HN200x100","HN250x125","HN400x200"])
def test_reviewed_steel_sections(spec):
    s=get_section(spec)
    for axis in ("x","y"):
        inertia=s["I"+axis+"_cm4"]
        radius=s["i"+axis+"_cm"]
        assert radius==pytest.approx(math.sqrt(inertia/s["A_cm2"]),rel=.007)
        edge=(s["h_mm"] if axis=="x" else s["b_mm"])/20
        if spec=="[10" and axis=="y":
            edge=4.8-1.52
        assert s["W"+axis+"_cm3"]==pytest.approx(inertia/edge,rel=.006)


@pytest.mark.parametrize("q",[0.,15.,80.])
def test_planar_minimum(q):
    cid="PM05-007"
    p=dict(CASES[cid],method="planar_min",surcharge_kPa=q)
    p.pop("slip_angle_deg")
    r=solve(cid,p)[0].result.results
    angle=r["critical_angle_deg"]
    assert 0<angle<math.degrees(math.atan(1/1.5))
    assert r["analytic_minimum"]==pytest.approx(r["Fs"])
    for da in (-.1,.1):
        nearby=solve(cid,dict(p,method="planar",slip_angle_deg=angle+da))[0]
        assert nearby.result.results["Fs"]>r["Fs"]
    for change in (dict(water_depth_m=1),dict(slip_angle_deg=20),dict(layers=p["layers"]*2)):
        with pytest.raises(ValueError):
            solve(cid,dict(p,**change))


def test_transfer():
    terms=[dict(resisting_kN_m=12,driving_kN_m=5,psi=.5),
           dict(resisting_kN_m=10,driving_kN_m=6,psi=.8),
           dict(resisting_kN_m=6,driving_kN_m=4)]
    p=dict(method="transfer",slope_height_m=5,slope_ratio_hv=1.2,
           slip_polyline=[[-3,0],[0,2],[3,4],[6,5]],transfer_terms=terms)
    s=solve("PM05-008",p)[0]
    assert s.result.results["Fs"]==pytest.approx((12*.4+10*.8+6)/(5*.4+6*.8+4))
    assert [row["weight"] for row in s.result.results["weighted_segments"]]==pytest.approx([.4,.8,1.])
    assert len(s.steps)==4
    for bad in (terms[:-1],terms[:2]+[dict(terms[-1],psi=1)], [dict(terms[0],psi=-1),*terms[1:]]):
        with pytest.raises(ValueError):
            solve("PM05-008",dict(p,transfer_terms=bad))


@pytest.mark.parametrize("family,step,span,dia,expected",[
    ("B",1.5,1.2,38,.1117),("Z",1.5,1.2,48.3,.1313),("B",2.,.6,None,.1047),
    ("Z",.5,1.8,None,.1301),("B",2.,.9,38,.1237),("Z",2.,.9,48.3,.1483)])
def test_frame_wind_reference(family,step,span,dia,expected):
    cid="PM02-039"
    wind=dict(type=family,w0_kPa=.4,mu_z=1.1,fully_braced=dia is not None)
    if dia:
        wind["diagonal_mm"]=dia
    p=dict(CASES[cid],step_m=step,span_m=span,open_frame_wind=wind)
    s=solve(cid,p)[0]
    assert s.result.results["wind_shielding"]==expected
    assert s.result.results["wind_standard_kPa"]==pytest.approx(.4*1.1*1.2*expected)
    assert any("wk=" in line for line in s.sheets[1].notes)
    for bad in [dict(wind,fully_braced=not wind["fully_braced"]),dict(wind,diagonal_mm=36)]:
        with pytest.raises(ValueError):
            solve(cid,dict(p,open_frame_wind=bad))
    with pytest.raises(ValueError):
        solve(cid,dict(p,span_m=1.23))


@pytest.mark.parametrize("cid,span,h,pitch,limit",[
    ("PM02-002",2.4,None,1.2,14),("PM02-002",4.8,None,.6,20),
    ("PM02-003",4.8,1.2,.9,7),("PM02-003",7.2,4.8,1.2,7),("PM02-003",9.6,6.,.6,38)])
def test_vertical_load_tables(cid,span,h,pitch,limit):
    table=dict(tube_mm=48,wall_mm=3.5,pitch_m=pitch,load_width_m=2,direct=True,includes_self_weight=True)
    if h:
        table["truss_height_m"]=h
    p=dict(CASES[cid],span_m=span,line_kN_m=2*limit,vertical_load_table=table)
    s=solve(cid,p)[0]
    assert s.result.results["vertical_limit_kPa"]==limit
    assert next(c for c in s.result.checks if "竖向荷载" in c.name).passed
    bad=solve(cid,dict(p,line_kN_m=2*limit+.1))[0]
    assert not next(c for c in bad.result.checks if "竖向荷载" in c.name).passed
    for change in [dict(tube_mm=48.3),dict(direct=False),dict(includes_self_weight=False),dict(pitch_m=.8)]:
        with pytest.raises(ValueError):
            solve(cid,dict(p,vertical_load_table={**table,**change}))


def test_form_and_fillet(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"scripts/safety_parity"))
    from form_values import Form
    from steel_review import fillets

    sample=b"\x05TForm\x03Top\x08MaxValue\x02\x32\x00\x00"
    form=Form(sample,0)
    form.component()
    assert form.values[0][3:6]==("MaxValue",0,"50")
    with pytest.raises((ValueError,IndexError)):
        Form(sample[:-3],0).component()
    v=fillets(400,200,8,13,13)
    assert v["A_cm2"]==pytest.approx(83.3707084)
    assert v["Ix_cm4"]==pytest.approx(23456.6201)
    assert v["Iy_cm4"]==pytest.approx(1735.71,abs=.01)
    assert v["Wx_cm3"]==pytest.approx(v["Ix_cm4"]/20)
    assert fillets(200,100,6,10,0)["A_cm2"]==30.8
